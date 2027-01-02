"""PackService: built-in pack lookup never leaves the packs folder."""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("yaml")

from apex.core.exceptions import NotFoundError  # noqa: E402
from apex.services.pack_service import PackService  # noqa: E402

MANIFEST = "version: 1\nagent: {name: helper}\n"


@pytest.fixture
def service(tmp_path: Path) -> PackService:
    good = tmp_path / "packs" / "hr"
    good.mkdir(parents=True)
    (good / "apex.yaml").write_text(MANIFEST)
    (good / "README.md").write_text("# HR\n\nHR policies.")
    broken = tmp_path / "packs" / "broken"
    broken.mkdir()
    (broken / "apex.yaml").write_text("version: 9")
    (tmp_path / "secret").mkdir()
    (tmp_path / "secret" / "apex.yaml").write_text(MANIFEST)
    (tmp_path / "packs" / "README.md").write_text("not a pack")
    return PackService(None, None, tmp_path / "packs")  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_list_skips_invalid_packs_and_files(service: PackService):
    assert [(p.name, p.description) for p in await service.list_builtin()] == [("hr", "HR policies.")]


@pytest.mark.asyncio
async def test_load_builtin(service: PackService):
    assert (await service.load_builtin("hr")).manifest.agent.name == "helper"


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["..", "../secret", "/etc", "secret", "nope", ".", "hr/../hr", "", "hr\x00"])
async def test_load_builtin_rejects_other_names(service: PackService, name: str):
    with pytest.raises(NotFoundError):
        await service.load_builtin(name)


@pytest.mark.asyncio
async def test_missing_packs_dir_lists_nothing(tmp_path: Path):
    assert await PackService(None, None, tmp_path / "none").list_builtin() == []  # type: ignore[arg-type]
