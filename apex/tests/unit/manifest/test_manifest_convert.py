"""Pure conversion manifest -> config and case <-> messages."""

from __future__ import annotations

from uuid import uuid4

from apex.manifest import (
    Lookup,
    Manifest,
    ManifestCase,
    agent_to_manifest,
    case_to_messages,
    manifest_to_config,
    messages_to_case,
)

MODEL, TOOL, KB = uuid4(), uuid4(), uuid4()
LOOKUP = Lookup(models={"gpt": MODEL}, tools={"lookup": TOOL}, knowledge={"policies": KB})


def _manifest(**agent) -> Manifest:
    return Manifest.model_validate({"version": 1, "agent": {"name": "a", **agent}})


def test_names_resolve_to_ids():
    result = manifest_to_config(
        _manifest(
            instructions="hi",
            model="gpt",
            temperature=0.0,
            max_tokens=100,
            tools=["lookup"],
            knowledge=["policies"],
            guardrails={"x": 1},
        ),
        LOOKUP,
    )
    assert result.errors == []
    assert result.config == {
        "system_message": "hi",
        "model_ref_id": str(MODEL),
        "temperature": 0.0,
        "max_tokens": 100,
        "tool_ids": [str(TOOL)],
        "knowledge_base_ids": [str(KB)],
        "guardrail_config": {"x": 1},
    }


def test_omitted_fields_are_absent_so_a_merge_keeps_them():
    assert manifest_to_config(_manifest(), LOOKUP).config == {}
    assert manifest_to_config(_manifest(instructions="only"), LOOKUP).config == {
        "system_message": "only"
    }


def test_empty_list_detaches_and_is_kept():
    config = manifest_to_config(_manifest(tools=[], knowledge=[]), LOOKUP).config
    assert config == {"tool_ids": [], "knowledge_base_ids": []}


def test_unknown_names_are_all_listed_and_no_config_is_returned():
    result = manifest_to_config(
        _manifest(model="nope", tools=["lookup", "ghost"], knowledge=["missing"]), LOOKUP
    )
    assert result.config == {}
    assert result.errors == [
        "model not found: nope",
        "tool not found: ghost",
        "knowledge base not found: missing",
    ]


def test_case_round_trip_keeps_turns_and_reference():
    case = ManifestCase(name="c", turns=["a", "b"], reference="ok")
    messages = case_to_messages(case)
    assert [m["role"] for m in messages] == ["user", "user", "assistant"]
    assert messages_to_case("c", messages) == case


def test_real_conversation_assistant_answers_are_not_a_reference():
    messages = [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"}]
    assert messages_to_case("c", messages) == ManifestCase(name="c", turns=["q"])
    assert messages_to_case("c", [{"role": "assistant", "content": "a"}]) is None


def test_agent_export_maps_ids_back_to_names():
    config = {
        "system_message": "hi",
        "model_ref_id": str(MODEL),
        "tool_ids": [str(TOOL)],
        "knowledge_base_ids": [str(KB)],
        "temperature": None,
    }
    agent = agent_to_manifest(
        "a", config, {str(MODEL): "gpt"}, {str(TOOL): "lookup"}, {str(KB): "policies"}
    )
    assert (agent.model, agent.tools, agent.knowledge) == ("gpt", ["lookup"], ["policies"])
