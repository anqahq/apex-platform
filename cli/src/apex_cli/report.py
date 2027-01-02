"""Render check results as a terminal table and as a PR comment."""

from __future__ import annotations

from typing import Any

from apex_cli.checks import all_passed, verdict

COMMENT_MARKER = "<!-- apex-check -->"
MAX_COMMENT_CHARS = 60_000  # GitHub rejects comments of 65,536 characters or more
Result = tuple[dict[str, Any], dict[str, Any]]


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value:.2f}"


def _delta(value: float | None) -> str:
    return "-" if value is None else f"{value:+.2f}"


def _cell(text: str | None, limit: int = 160) -> str:
    flat = " ".join((text or "-").split()).replace("|", "\\|")
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    widths = [max(len(r[i]) for r in [headers, *rows]) for i in range(len(headers))]

    def fmt(row: list[str]) -> str:
        return "  ".join(c.ljust(w) for c, w in zip(row, widths)).rstrip()

    return [fmt(headers), *(fmt(r) for r in rows)]


def _summary_row(suite: dict[str, Any], check: dict[str, Any]) -> list[str]:
    return [
        suite["name"], verdict(check), _num(check.get("baseline_overall")),
        _num(check.get("new_overall")), _delta(check.get("delta")),
        str(len(check.get("regressed_items") or [])),
    ]


_SUMMARY_HEADERS = ["suite", "result", "live", "draft", "delta", "regressed"]


def render_table(results: list[Result]) -> str:
    lines = _table(_SUMMARY_HEADERS, [_summary_row(s, c) for s, c in results])
    for suite, check in results:
        for reason in check.get("reasons") or []:
            lines.append(f"{suite['name']}: {reason}")
        if check.get("error"):
            lines.append(f"{suite['name']}: error: {check['error']}")
    return "\n".join(lines)


def _md_suite(suite: dict[str, Any], check: dict[str, Any]) -> list[str]:
    lines = [
        f"### {suite['name']}: {verdict(check)}",
        "",
        f"Overall {_num(check.get('baseline_overall'))} (live) → {_num(check.get('new_overall'))} "
        f"(draft), delta {_delta(check.get('delta'))}.",
    ]
    lines += [f"- {reason}" for reason in check.get("reasons") or []]
    if check.get("error"):
        lines.append(f"- error: {_cell(check['error'])}")
    regressed = check.get("regressed_items") or []
    if regressed:
        lines += ["", "| Regressed item | Live | Draft | Delta | Live answer | Draft answer |", "|---|---|---|---|---|---|"]
        lines += [
            f"| {_cell(i['label'], 60)} | {_num(i.get('baseline_avg_score'))} | {_num(i.get('new_avg_score'))} "
            f"| {_delta(i.get('delta'))} | {_cell(i.get('baseline_answer'))} | {_cell(i.get('new_answer'))} |"
            for i in regressed
        ]
    return lines


def render_markdown(results: list[Result]) -> str:
    head = "Apex check: " + ("passed" if all_passed(results) else "failed")
    lines = [COMMENT_MARKER, f"## {head}", "", "| Suite | Result | Live | Draft | Delta | Regressed |", "|---|---|---|---|---|---|"]
    lines += ["| " + " | ".join(_summary_row(s, c)) + " |" for s, c in results]
    for suite, check in results:
        lines += ["", *_md_suite(suite, check)]
    text = "\n".join(lines) + "\n"
    if len(text) <= MAX_COMMENT_CHARS:
        return text
    return text[:MAX_COMMENT_CHARS].rsplit("\n", 1)[0] + "\n\n_Truncated: see the job log for the full table._\n"
