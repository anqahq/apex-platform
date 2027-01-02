from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[2]


def test_single_alembic_head_and_fulltext_revision_chained():
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["b3f7a1c9d205"]
    assert script.get_revision("a7c1e4f2b9d3").down_revision == "c3d8e5f1a002"
    assert script.get_revision("b4e9a1c7d205").down_revision == "a7c1e4f2b9d3"
    assert script.get_revision("c5f2b8d3e107").down_revision == "b4e9a1c7d205"
    assert script.get_revision("d6a3c9e4f218").down_revision == "c5f2b8d3e107"
    assert script.get_revision("e7b4d0a5c329").down_revision == "d6a3c9e4f218"
    assert script.get_revision("f8c5e1b6d430").down_revision == "e7b4d0a5c329"
    assert script.get_revision("a9d6f2c7e541").down_revision == "f8c5e1b6d430"
    assert script.get_revision("b3f7a1c9d205").down_revision == "a9d6f2c7e541"
