"""Pydantic schema of `apex.yaml` (version 1). Omitted fields mean "leave as is"."""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator

MANIFEST_VERSION = 1


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _duplicates(names: list[str]) -> list[str]:
    return sorted(n for n, count in Counter(names).items() if count > 1)


class ManifestAgent(_Strict):
    name: str = Field(..., min_length=1, max_length=255)
    instructions: Optional[str] = Field(None, description="System prompt.")
    model: Optional[str] = Field(
        None, description="Model-ref name. Omitted: keep the agent's model (new agent: the org's default agent's)."
    )
    temperature: Optional[float] = Field(None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(None, ge=1)
    tools: Optional[list[str]] = Field(
        None, description="Tool names. Omitted: keep the current tools; [] detaches all."
    )
    knowledge: Optional[list[str]] = Field(
        None, description="Knowledge base names. Omitted: keep the current ones; [] detaches all."
    )
    guardrails: Optional[dict[str, Any]] = Field(
        None, description="Guardrail configuration, as in the agent's guardrail_config."
    )

    @model_validator(mode="after")
    def _unique_references(self) -> ManifestAgent:
        for field, names in (("tools", self.tools), ("knowledge", self.knowledge)):
            if names and (dup := _duplicates(names)):
                raise ValueError(f"{field}: duplicate names {dup}")
        return self


class ManifestJudge(_Strict):
    name: str = Field(..., min_length=1, max_length=255)
    rubric: Optional[dict[str, Any]] = None
    prompt_template: Optional[str] = Field(
        None, description="Judge prompt; omitted: the default judge prompt."
    )


class ManifestCase(_Strict):
    name: str = Field(..., min_length=1, max_length=255)
    turns: list[str] = Field(..., min_length=1, description="User messages, replayed in order.")
    reference: Optional[str] = Field(None, description="Expected answer, kept with the case.")


class ManifestSuite(_Strict):
    name: str = Field(..., min_length=1, max_length=255)
    run_on_change: bool = False
    cases: list[ManifestCase] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_cases(self) -> ManifestSuite:
        if dup := _duplicates([c.name for c in self.cases]):
            raise ValueError(f"suite {self.name!r}: duplicate case names {dup}")
        return self


class Manifest(_Strict):
    version: Literal[1]
    agent: ManifestAgent
    judge: Optional[ManifestJudge] = None
    suites: list[ManifestSuite] = Field(default_factory=list)

    @model_validator(mode="after")
    def _unique_suites(self) -> Manifest:
        if dup := _duplicates([s.name for s in self.suites]):
            raise ValueError(f"duplicate suite names {dup}")
        return self
