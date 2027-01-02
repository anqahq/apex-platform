from apex_cli.report import COMMENT_MARKER, render_markdown, render_table

SUITE = {"id": "s1", "name": "faq"}
FAILED = {
    "status": "completed", "passed": False, "baseline_overall": 4.5, "new_overall": 3.5, "delta": -1.0,
    "reasons": ["overall fell by 1.00"],
    "regressed_items": [{
        "label": "refund | policy", "baseline_avg_score": 5, "new_avg_score": 2, "delta": -3,
        "baseline_answer": "30 days", "new_answer": "no idea\nsorry", "regressed": True,
    }],
}
PASSED = {"status": "completed", "passed": True, "baseline_overall": 4.0, "new_overall": 4.1, "delta": 0.1,
          "reasons": [], "regressed_items": []}


def test_table_shows_verdict_and_reasons():
    out = render_table([(SUITE, FAILED)])
    assert "FAIL" in out and "-1.00" in out and "faq: overall fell by 1.00" in out


def test_markdown_has_marker_regressed_row_and_escaped_cells():
    out = render_markdown([(SUITE, FAILED)])
    assert out.startswith(COMMENT_MARKER) and "Apex check: failed" in out
    assert "refund \\| policy" in out and "no idea sorry" in out


def test_markdown_passed_has_no_regressed_table():
    out = render_markdown([(SUITE, PASSED)])
    assert "Apex check: passed" in out and "Regressed item" not in out


def test_failed_check_status_is_error():
    out = render_table([(SUITE, {"status": "failed", "passed": None, "error": "boom", "regressed_items": []})])
    assert "ERROR" in out and "error: boom" in out


def test_markdown_is_truncated_under_the_github_limit():
    many = {**FAILED, "regressed_items": FAILED["regressed_items"] * 400}
    out = render_markdown([(SUITE, {**many, "regressed_items": [
        {**i, "new_answer": "x" * 160} for i in many["regressed_items"]]})])
    assert len(out) < 65_536 and "Truncated" in out
