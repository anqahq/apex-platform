"""Zip validation for uploaded packs: every unsafe archive is refused before extraction."""

from __future__ import annotations

import io
import stat
import struct
import zipfile
from pathlib import Path

import pytest

from apex.core.exceptions import PayloadTooLargeError, ValidationError
from apex.packs import ZipLimits, extract_zip
from apex.packs.archive import _copy_bounded

from .zips import make_zip


def test_extracts_regular_files(tmp_path: Path):
    data = make_zip({"apex.yaml": b"version: 1", "knowledge/kb/a.md": b"hello", "knowledge/": b""})
    written = extract_zip(data, tmp_path)
    assert {p.relative_to(tmp_path).as_posix() for p in written} == {"apex.yaml", "knowledge/kb/a.md"}
    assert (tmp_path / "knowledge/kb/a.md").read_bytes() == b"hello"


@pytest.mark.parametrize(
    "name",
    ["/etc/passwd", "../evil.md", "a/../../evil.md", "a/./b.md", "a//b.md", "C:/x.md", "C:evil.md", "a\\b.md", "..\\x.md"],
)
def test_unsafe_names_are_refused(tmp_path: Path, name: str):
    with pytest.raises(ValidationError):
        extract_zip(make_zip({name: b"x"}), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_nothing_is_written_when_a_later_entry_is_unsafe(tmp_path: Path):
    with pytest.raises(ValidationError):
        extract_zip(make_zip({"apex.yaml": b"ok", "../evil": b"x"}), tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_symlink_is_refused(tmp_path: Path):
    link = make_zip({"knowledge/kb/link.md": (b"/etc/passwd", stat.S_IFLNK | 0o777)})
    with pytest.raises(ValidationError, match="symlink"):
        extract_zip(link, tmp_path)


@pytest.mark.parametrize("kind", [stat.S_IFIFO, stat.S_IFCHR, stat.S_IFBLK, stat.S_IFSOCK])
def test_special_files_are_refused(tmp_path: Path, kind: int):
    with pytest.raises(ValidationError):
        extract_zip(make_zip({"x": (b"", kind | 0o644)}), tmp_path)


def test_duplicate_names_are_refused(tmp_path: Path):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("a.md", b"1")
        archive.writestr("A.md", b"2")
    with pytest.raises(ValidationError, match="Duplicate"):
        extract_zip(buffer.getvalue(), tmp_path)


def test_file_count_cap(tmp_path: Path):
    data = make_zip({f"f{i}.md": b"x" for i in range(4)})
    with pytest.raises(PayloadTooLargeError):
        extract_zip(data, tmp_path, ZipLimits(max_files=3))


def test_declared_total_size_cap_is_checked_before_extracting(tmp_path: Path):
    data = make_zip({"a.md": b"x" * 600, "b.md": b"x" * 600})
    with pytest.raises(PayloadTooLargeError):
        extract_zip(data, tmp_path, ZipLimits(max_total_bytes=1000, max_file_bytes=1000))
    assert list(tmp_path.iterdir()) == []


def test_single_file_size_cap(tmp_path: Path):
    with pytest.raises(PayloadTooLargeError):
        extract_zip(make_zip({"a.md": b"x" * 100}), tmp_path, ZipLimits(max_file_bytes=99))


def test_zip_bomb_is_refused_by_declared_size(tmp_path: Path):
    bomb = make_zip({"big.txt": b"\0" * (5 * 1024 * 1024)}, zipfile.ZIP_DEFLATED)
    assert len(bomb) < 20_000
    with pytest.raises(PayloadTooLargeError):
        extract_zip(bomb, tmp_path, ZipLimits(max_total_bytes=1024 * 1024))


def test_stream_longer_than_declared_is_cut_off(tmp_path: Path):
    """The copy counts the bytes it reads: a stream past its declared size (or the budget) is refused."""
    with pytest.raises(PayloadTooLargeError):
        _copy_bounded(io.BytesIO(b"x" * 5000), tmp_path / "a.md", declared=100, budget=10_000)
    with pytest.raises(PayloadTooLargeError):
        _copy_bounded(io.BytesIO(b"x" * 5000), tmp_path / "b.md", declared=5000, budget=100)
    assert _copy_bounded(io.BytesIO(b"x" * 100), tmp_path / "c.md", declared=100, budget=100) == 100


def test_lying_header_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    real = zipfile.ZipFile.infolist

    def lie(self):
        infos = real(self)
        for info in infos:
            info.file_size = 100
        return infos

    monkeypatch.setattr(zipfile.ZipFile, "infolist", lie)
    with pytest.raises((PayloadTooLargeError, ValidationError)):
        extract_zip(make_zip({"a.md": b"x" * 5000}), tmp_path)


def test_encrypted_entries_are_refused(tmp_path: Path):
    data = bytearray(make_zip({"a.md": b"secret"}))
    data[data.index(b"PK\x03\x04") + 6] |= 0x1
    central = data.index(b"PK\x01\x02")
    data[central + 8] |= 0x1
    with pytest.raises(ValidationError):
        extract_zip(bytes(data), tmp_path)


def test_not_a_zip(tmp_path: Path):
    with pytest.raises(ValidationError, match="not a valid zip"):
        extract_zip(b"this is not a zip", tmp_path)


def _entries_zip(count: int) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for i in range(count):
            archive.writestr(f"knowledge/kb/{i}.md", b"")
    return buffer.getvalue()


def test_many_entries_are_refused_from_the_directory_record_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    def parsed(*_args, **_kwargs):
        raise AssertionError("the directory was parsed")

    data = _entries_zip(300)  # built before the patch: building it needs ZipFile
    monkeypatch.setattr(zipfile, "ZipFile", parsed)
    with pytest.raises(PayloadTooLargeError):
        extract_zip(data, tmp_path)


def _with_zip64_record(data: bytes, entries: int) -> bytes:
    """`data` with a ZIP64 end record claiming `entries` inserted before its classic end record."""
    eocd = data.rfind(b"PK\x05\x06")
    record = struct.pack("<4sQHHIIQQQQ", b"PK\x06\x06", 44, 45, 45, 0, 0, entries, entries, 46 * entries, 0)
    locator = struct.pack("<4sIQI", b"PK\x06\x07", 0, eocd, 1)
    return data[:eocd] + record + locator + data[eocd:]


def test_zip64_archives_are_refused_even_when_the_classic_record_looks_small(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data = _with_zip64_record(_entries_zip(1), 400_000)  # classic record: 1 entry; zipfile would trust the ZIP64 one
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a, **k: (_ for _ in ()).throw(AssertionError("parsed")))
    with pytest.raises(ValidationError, match="ZIP64"):
        extract_zip(data, tmp_path)


def test_a_real_zip64_archive_is_refused(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    data = _entries_zip(0xFFFF + 1)  # more than 65535 entries: zipfile writes a ZIP64 end record
    assert b"PK\x06\x06" in data
    monkeypatch.setattr(zipfile, "ZipFile", lambda *a, **k: (_ for _ in ()).throw(AssertionError("parsed")))
    with pytest.raises(ValidationError, match="ZIP64"):
        extract_zip(data, tmp_path)


def test_a_lying_entry_count_does_not_hide_a_large_directory(tmp_path: Path):
    data = bytearray(_entries_zip(6000))  # ~ 370 KB of directory
    eocd = data.rfind(b"PK\x05\x06")
    data[eocd + 8 : eocd + 12] = (1).to_bytes(2, "little") * 2
    with pytest.raises(PayloadTooLargeError):
        extract_zip(bytes(data), tmp_path)


def test_a_file_without_a_directory_record_is_not_a_zip(tmp_path: Path):
    with pytest.raises(ValidationError):
        extract_zip(b"PK\x03\x04" + b"x" * 100, tmp_path)


def test_default_caps():
    assert ZipLimits().max_total_bytes == 20 * 1024 * 1024
