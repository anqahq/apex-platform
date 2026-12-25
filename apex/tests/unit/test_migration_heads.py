from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[2]


def test_single_alembic_head_and_fulltext_revision_chained():
    cfg = Config()
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    script = ScriptDirectory.from_config(cfg)
    assert script.get_heads() == ["a7c1e4f2b9d3"]
    assert script.get_revision("a7c1e4f2b9d3").down_revision == "19e79ba12d30"
