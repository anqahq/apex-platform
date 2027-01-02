from pathlib import Path

from apex_cli import checks
from apex_cli.cli import app

MANIFEST = """\
version: 1
agent:
  name: helper
  instructions: Be brief.
suites:
  - name: faq
    cases: [{name: q1, turns: [hi]}]
"""


def project(tmp_path: Path, with_knowledge: bool = False) -> Path:
    (tmp_path / "apex.yaml").write_text(MANIFEST)
    if with_knowledge:
        kb = tmp_path / "knowledge" / "handbook"
        kb.mkdir(parents=True)
        (kb / "refunds.md").write_text("30 days")
        (kb / "logo.png").write_bytes(b"\x89PNG")
    return tmp_path


def test_push_syncs_knowledge_then_applies_draft(api, runner, tmp_path):
    api.on("GET", "/knowledge/knowledge-bases", [])
    api.on("POST", "/knowledge/knowledge-bases", {"id": "kb1"})
    api.on("GET", "/knowledge/knowledge-bases/kb1/documents", [])
    api.on("POST", "/knowledge/knowledge-bases/kb1/documents", {"documents": []})
    api.on("POST", "/manifest/apply", {"agent_id": "a1"})
    result = runner.invoke(app, ["push", str(project(tmp_path, True))])
    assert result.exit_code == 0, result.output
    assert "skipped" in result.output and "logo.png" in result.output
    upload = api.posted("/knowledge/knowledge-bases/kb1/documents")[0]["documents"][0]
    assert upload["source"] == "refunds.md" and len(upload["metadata"]["sha256"]) == 64
    assert api.calls[-1][1] == "/manifest/apply"
    assert api.posted("/manifest/apply")[0]["mode"] == "draft"
    assert api.posted("/manifest/apply")[0]["manifest"]["agent"]["name"] == "helper"


def test_push_without_manifest_exits_2(api, runner, tmp_path):
    result = runner.invoke(app, ["push", str(tmp_path)])
    assert result.exit_code == 2 and "apex.yaml not found" in result.output


def test_push_reports_api_rejection(api, runner, tmp_path):
    api.on("POST", "/manifest/apply", __import__("httpx").Response(422, json={"detail": "unknown tools: x"}))
    result = runner.invoke(app, ["push", str(project(tmp_path))])
    assert result.exit_code == 2 and "unknown tools: x" in result.output


def _wire_check(api, check):
    api.on("GET", "/agents", [{"id": "a1", "name": "helper"}, {"id": "a2", "name": "other"}])
    api.on("GET", "/evaluation/test-suites", {"items": [
        {"id": "s1", "name": "faq", "agent_id": "a1"}, {"id": "s2", "name": "x", "agent_id": "a2"}]})
    api.on("POST", "/evaluation/test-suites/s1/check", {"check_id": "c1"})
    api.on("GET", "/evaluation/checks/c1", check)


def test_test_passes_and_writes_markdown(api, runner, tmp_path):
    _wire_check(api, {"status": "completed", "passed": True, "baseline_overall": 4, "new_overall": 4,
                      "delta": 0, "reasons": [], "regressed_items": []})
    out = tmp_path / "out.md"
    result = runner.invoke(app, ["test", str(project(tmp_path)), "--markdown", str(out), "--max-drop", "0.5"])
    assert result.exit_code == 0, result.output
    assert "PASS" in result.output and "Apex check: passed" in out.read_text()
    assert api.posted("/evaluation/test-suites/s1/check") == [{"target": "draft", "max_drop": 0.5}]
    assert api.posted("/evaluation/test-suites/s2/check") == []


def test_test_exits_1_on_regression(api, runner, tmp_path):
    _wire_check(api, {"status": "completed", "passed": False, "baseline_overall": 4, "new_overall": 2,
                      "delta": -2, "reasons": ["overall fell by 2.00"], "regressed_items": []})
    result = runner.invoke(app, ["test", str(project(tmp_path))])
    assert result.exit_code == 1 and "FAIL" in result.output


def test_test_unknown_suite_exits_2(api, runner, tmp_path):
    _wire_check(api, {})
    result = runner.invoke(app, ["test", str(project(tmp_path)), "--suite", "nope"])
    assert result.exit_code == 2 and "nope" in result.output


def test_run_checks_polls_until_done():
    from apex_cli.client import ApexClient
    import httpx

    states = iter([{"status": "running"}, {"status": "completed", "passed": True}])

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, json={"check_id": "c1"})
        return httpx.Response(200, json=next(states))

    client = ApexClient("http://x", "k", httpx.MockTransport(handler))
    sleeps: list[float] = []
    results = checks.run_checks(client, [{"id": "s1", "name": "faq"}], "draft", checks.Thresholds(), 60,
                                poll_interval=1, sleep=sleeps.append)
    assert results[0][1]["passed"] is True and sleeps == [1]


def test_run_checks_times_out():
    import httpx
    import pytest

    from apex_cli.client import ApexClient, ApexError

    client = ApexClient("http://x", "k", httpx.MockTransport(
        lambda r: httpx.Response(200, json={"check_id": "c1", "status": "running"})))
    ticks = iter(range(0, 1000, 100))
    with pytest.raises(ApexError, match="still running"):
        checks.run_checks(client, [{"id": "s1", "name": "faq"}], "draft", checks.Thresholds(), 60,
                          sleep=lambda s: None, clock=lambda: float(next(ticks)))


def test_ship_posts_note(api, runner, tmp_path):
    api.on("GET", "/agents", [{"id": "a1", "name": "helper"}])
    api.on("POST", "/agents/a1/draft/ship", {"id": "a1"})
    result = runner.invoke(app, ["ship", str(project(tmp_path)), "--note", "v2"])
    assert result.exit_code == 0 and api.posted("/agents/a1/draft/ship") == [{"note": "v2"}]


def test_export_prints_yaml(api, runner):
    api.on("GET", "/agents", [{"id": "a1", "name": "helper"}])
    api.on("GET", "/agents/a1/manifest", {"version": 1, "agent": {"name": "helper"}})
    result = runner.invoke(app, ["export", "helper"])
    assert result.exit_code == 0 and "name: helper" in result.output


def test_missing_env_exits_2(runner, tmp_path, monkeypatch):
    monkeypatch.delenv("APEX_URL", raising=False)
    monkeypatch.delenv("APEX_API_KEY", raising=False)
    result = runner.invoke(app, ["push", str(project(tmp_path))])
    assert result.exit_code == 2 and "APEX_URL" in result.output
