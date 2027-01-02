import importlib.util
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
path = next((ROOT / "migrations" / "versions").glob("a9d6f2c7e541_*.py"))
spec = importlib.util.spec_from_file_location("unique_names_migration", path)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)

ORG_A, ORG_B = uuid4(), uuid4()


def renamed(rows):
    return {row_id: name for row_id, name in migration.plan_renames(rows)}


def test_oldest_keeps_name_and_later_ones_are_numbered():
    a, b, c = uuid4(), uuid4(), uuid4()
    assert renamed([(a, ORG_A, "x"), (b, ORG_A, "x"), (c, ORG_A, "x")]) == {b: "x (2)", c: "x (3)"}


def test_other_orgs_and_distinct_names_are_untouched():
    rows = [(uuid4(), ORG_A, "x"), (uuid4(), ORG_B, "x"), (uuid4(), ORG_A, "y")]
    assert migration.plan_renames(rows) == []


def test_suffix_skips_names_already_in_use():
    a, b, c = uuid4(), uuid4(), uuid4()
    assert renamed([(a, ORG_A, "x"), (b, ORG_A, "x (2)"), (c, ORG_A, "x")]) == {c: "x (3)"}


def test_long_names_are_cut_to_fit_the_column():
    a, b = uuid4(), uuid4()
    name = "n" * 255
    result = renamed([(a, ORG_A, name), (b, ORG_A, name)])
    assert result[b] == "n" * 251 + " (2)" and len(result[b]) == 255
