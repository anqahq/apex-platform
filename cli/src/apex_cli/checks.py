"""Start checks for an agent's suites and wait for their verdicts."""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from apex_cli.client import ApexClient, ApexError


@dataclass(frozen=True)
class Thresholds:
    max_drop: float = 0.3
    min_score: float | None = None
    max_regressed_items: int | None = None

    def body(self, target: str, judge_config_id: str | None = None) -> dict[str, Any]:
        optional = {
            "min_score": self.min_score,
            "max_regressed_items": self.max_regressed_items,
            "judge_config_id": judge_config_id,
        }
        return {
            "target": target,
            "max_drop": self.max_drop,
            **{k: v for k, v in optional.items() if v is not None},
        }


def find_agent_id(client: ApexClient, name: str) -> str:
    for agent in client.get("/agents", limit=1000):
        if agent["name"] == name:
            return str(agent["id"])
    raise ApexError(f"agent {name!r} not found; run `apex push` first")


def find_judge_id(client: ApexClient, name: str) -> str:
    ids = [
        str(judge["id"])
        for judge in client.get("/evaluation/judge-configs", limit=500)["items"]
        if judge["name"] == name
    ]
    if len(ids) > 1:
        raise ApexError(f"{len(ids)} judges are named {name!r}; give the judge a unique name")
    if not ids:
        raise ApexError(f"judge {name!r} not found; add `judge` to apex.yaml and run `apex push`")
    return ids[0]


def select_suites(
    client: ApexClient, agent_id: str, wanted: list[str]
) -> list[dict[str, Any]]:
    """The agent's suites, narrowed to `wanted` names when given."""
    suites = [
        s for s in client.get("/evaluation/test-suites", limit=500)["items"]
        if s.get("agent_id") == agent_id and (not wanted or s["name"] in wanted)
    ]
    missing = sorted(set(wanted) - {s["name"] for s in suites})
    if missing:
        raise ApexError(f"no such suite for this agent: {', '.join(missing)}")
    if not suites:
        raise ApexError("this agent has no test suites; add `suites` to apex.yaml and push")
    return suites


def is_done(check: dict[str, Any]) -> bool:
    return bool(check["status"] != "running")


def run_checks(
    client: ApexClient,
    suites: list[dict[str, Any]],
    target: str,
    thresholds: Thresholds,
    timeout: float,
    judge_config_id: str | None = None,
    poll_interval: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """Start one check per suite (they run side by side on the server), then poll until all finish.

    Returns (suite, check) pairs in input order."""
    started = {
        s["id"]: client.post(f"/evaluation/test-suites/{s['id']}/check", thresholds.body(target, judge_config_id))["check_id"]
        for s in suites
    }
    deadline = clock() + timeout
    results: dict[str, dict[str, Any]] = {}
    while len(results) < len(suites):
        for suite in suites:
            if suite["id"] not in results:
                check = client.get(f"/evaluation/checks/{started[suite['id']]}")
                if is_done(check):
                    results[suite["id"]] = check
        if len(results) < len(suites):
            if clock() >= deadline:
                raise ApexError(f"checks still running after {timeout:.0f}s")
            sleep(poll_interval)
    return [(s, results[s["id"]]) for s in suites]


def verdict(check: dict[str, Any]) -> str:
    if check["status"] == "failed":
        return "ERROR"
    return "PASS" if check["passed"] else "FAIL"


def all_passed(results: list[tuple[dict[str, Any], dict[str, Any]]]) -> bool:
    return all(verdict(check) == "PASS" for _, check in results)
