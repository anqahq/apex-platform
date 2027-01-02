"""The `apex` command: push, test, ship, export."""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from pathlib import Path
from typing import Annotated, Any, ParamSpec, TypeVar

import typer
import yaml

from apex_cli import checks, knowledge, manifest_file, pack as pack_files, report
from apex_cli.client import ApexClient, ApexError, client_from_env

app = typer.Typer(no_args_is_help=True, pretty_exceptions_show_locals=False, help="Test and ship Apex agents from files.")

pack_app = typer.Typer(no_args_is_help=True, help="Install ready-made packs (agent, documents, tests).")
app.add_typer(pack_app, name="pack")

P = ParamSpec("P")
R = TypeVar("R")
DirArg = Annotated[Path, typer.Argument(help="Directory with apex.yaml")]


def make_client() -> ApexClient:
    return client_from_env()


def _handle_errors(fn: Callable[P, R]) -> Callable[P, R]:
    @wraps(fn)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return fn(*args, **kwargs)
        except ApexError as exc:
            typer.echo(f"apex: {exc}", err=True)
            raise typer.Exit(2) from exc

    return wrapper


@app.command()
@_handle_errors
def push(directory: DirArg = Path(".")) -> None:
    """Sync knowledge/<kb>/ files, then apply apex.yaml as the agent's draft."""
    manifest = manifest_file.load_manifest(directory)
    client = make_client()
    scan = knowledge.scan_knowledge_dir(directory)
    for path in scan.skipped:
        typer.echo(f"skipped {path} (only .md and .txt are synced)", err=True)
    for kb, plan in knowledge.sync_all(client, scan.kbs).items():
        typer.echo(
            f"knowledge {kb}: {len(plan.upload)} uploaded, {len(plan.unchanged)} unchanged"
        )
    result = client.post("/manifest/apply", {"manifest": manifest, "mode": "draft"})
    name = manifest_file.agent_name(manifest)
    if result.get("created"):
        typer.echo(f"created agent {name} ({result['agent_id']}): new agents go live at once; the draft holds the same config")
    else:
        typer.echo(f"updated the draft of {name} ({result['agent_id']}); live chats are unchanged until `apex ship`")


@app.command()
@_handle_errors
def test(
    directory: DirArg = Path("."),
    suite: Annotated[list[str] | None, typer.Option(help="Suite name; repeat for several. Default: all of apex.yaml")] = None,
    target: Annotated[str, typer.Option(help="draft or version:N")] = "draft",
    max_drop: Annotated[float, typer.Option(min=0.0, help="Largest allowed fall of the overall score")] = 0.3,
    min_score: Annotated[float | None, typer.Option(min=0.0, help="Lowest allowed overall score")] = None,
    max_regressed_items: Annotated[int | None, typer.Option(min=0, help="Most items allowed to regress")] = None,
    markdown: Annotated[Path | None, typer.Option(help="Write the result as Markdown to this file")] = None,
    timeout: Annotated[float, typer.Option(min=1.0, help="Seconds to wait for the checks")] = 1800.0,
    judge: Annotated[str | None, typer.Option(help="Judge config name; default: the `judge` of apex.yaml, else the suite's last judge")] = None,
) -> None:
    """Check the draft against live for each suite; exit 1 if any check fails."""
    manifest = manifest_file.load_manifest(directory)
    client = make_client()
    agent_id = checks.find_agent_id(client, manifest_file.agent_name(manifest))
    wanted = suite or manifest_file.suite_names(manifest)
    suites = checks.select_suites(client, agent_id, wanted)
    judge_name = judge or manifest_file.judge_name(manifest)
    results = checks.run_checks(
        client, suites, target, checks.Thresholds(max_drop, min_score, max_regressed_items), timeout,
        judge_config_id=checks.find_judge_id(client, judge_name) if judge_name else None,
    )
    typer.echo(report.render_table(results))
    if markdown:
        markdown.write_text(report.render_markdown(results), encoding="utf-8")
    raise typer.Exit(0 if checks.all_passed(results) else 1)


@app.command()
@_handle_errors
def ship(
    directory: DirArg = Path("."),
    note: Annotated[str | None, typer.Option(help="Version note")] = None,
) -> None:
    """Ship the agent's draft (it becomes the live config)."""
    manifest = manifest_file.load_manifest(directory)
    client = make_client()
    agent_id = checks.find_agent_id(client, manifest_file.agent_name(manifest))
    client.post(f"/agents/{agent_id}/draft/ship", {"note": note} if note else None)
    typer.echo(f"shipped the draft of {manifest_file.agent_name(manifest)}")


@app.command()
@_handle_errors
def export(
    agent: Annotated[str | None, typer.Argument(help="Agent name; default: the one in ./apex.yaml")] = None,
    draft: Annotated[bool, typer.Option(help="Export the draft instead of the live config")] = False,
    judge: Annotated[str | None, typer.Option(help="Judge config name to include")] = None,
    output: Annotated[Path | None, typer.Option(help="Write to this file instead of stdout")] = None,
) -> None:
    """Write an agent, its suites and optionally a judge as apex.yaml."""
    name = agent or manifest_file.agent_name(manifest_file.load_manifest(Path(".")))
    client = make_client()
    params: dict[str, Any] = {"draft": draft, **({"judge": judge} if judge else {})}
    text = yaml.safe_dump(
        client.get(f"/agents/{checks.find_agent_id(client, name)}/manifest", **params),
        sort_keys=False, allow_unicode=True,
    )
    if output:
        output.write_text(text, encoding="utf-8")
    else:
        typer.echo(text, nl=False)


@pack_app.command("install")
@_handle_errors
def pack_install(
    source: Annotated[str, typer.Argument(help="Pack folder, or a git URL (cloned locally, then uploaded)")],
    path: Annotated[str, typer.Option(help="Folder inside a cloned repository")] = ".",
) -> None:
    """Zip a pack folder and install it: agent, knowledge bases, judge and test suites."""
    client = make_client()
    if pack_files.is_git_url(source):
        with pack_files.clone(source) as repo:
            data = pack_files.build_zip(_inside(repo, path))
    else:
        data = pack_files.build_zip(Path(source))
    result = client.upload("/packs/install", "pack.zip", data, "application/zip")
    typer.echo(
        f"installed agent {result['agent_name']} ({result['agent_id']}) with {result['documents']} document(s); "
        "run `apex test` to check it"
    )


def _inside(root: Path, sub: str) -> Path:
    target = (root / sub).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ApexError("--path must stay inside the repository")
    return target
