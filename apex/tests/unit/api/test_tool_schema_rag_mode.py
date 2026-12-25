import pytest
from pydantic import ValidationError

from apex.api.v1.schemas.tools import ToolCreate, ToolUpdate


def _create(config):
    return ToolCreate(name="t", description="d", tool_type="rag", config=config)


@pytest.mark.parametrize("mode", ["generate", "retrieve"])
def test_valid_rag_mode_accepted(mode) -> None:
    assert _create({"rag_mode": mode}).config == {"rag_mode": mode}
    assert ToolUpdate(config={"rag_mode": mode}).config == {"rag_mode": mode}


def test_config_without_rag_mode_accepted() -> None:
    assert _create({}).config == {}
    assert ToolUpdate().config is None


def test_unknown_rag_mode_rejected() -> None:
    with pytest.raises(ValidationError):
        _create({"rag_mode": "bogus"})
    with pytest.raises(ValidationError):
        ToolUpdate(config={"rag_mode": "bogus"})
