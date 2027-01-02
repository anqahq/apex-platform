"""Safe extraction of an uploaded pack zip: every member is checked before any byte is written."""

from __future__ import annotations

import io
import re
import stat
import struct
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import IO

from apex.core.exceptions import PayloadTooLargeError, ValidationError

CHUNK = 64 * 1024
MAX_NAME_LENGTH = 255
MAX_DEPTH = 8
_DRIVE = re.compile(r"^[A-Za-z]:")


@dataclass(frozen=True)
class ZipLimits:
    max_files: int = 200
    max_total_bytes: int = 20 * 1024 * 1024  # a pack is text; 20 MB is ~25k chunks to embed
    max_file_bytes: int = 50 * 1024 * 1024
    max_directory_bytes: int = 256 * 1024  # central directory: ~1 KB per allowed entry


_EOCD = b"PK\x05\x06"
_EOCD_SIZE = 22
_ZIP64_LOCATOR = b"PK\x06\x07"
_ZIP64_LOCATOR_SIZE = 20
_ZIP64_RECORD = b"PK\x06\x06"
_MAX_EOCD_COMMENT = 0xFFFF


def _directory_size(data: bytes) -> tuple[int, int]:
    """(entry count, central directory bytes) read from the end-of-central-directory record, ZIP64 included."""
    at = data.rfind(_EOCD, max(0, len(data) - _EOCD_SIZE - _MAX_EOCD_COMMENT))
    if at < 0 or at + _EOCD_SIZE > len(data):
        raise ValidationError("The file is not a valid zip archive.")
    entries, size, offset = struct.unpack_from("<HII", data, at + 10)
    if entries == 0xFFFF or 0xFFFFFFFF in (size, offset):
        locator = at - _ZIP64_LOCATOR_SIZE
        if locator < 0 or data[locator : locator + 4] != _ZIP64_LOCATOR:
            raise ValidationError("The file is not a valid zip archive.")
        (record,) = struct.unpack_from("<Q", data, locator + 8)
        if data[record : record + 4] != _ZIP64_RECORD or record + 56 > len(data):
            raise ValidationError("The file is not a valid zip archive.")
        entries, size = struct.unpack_from("<QQ", data, record + 32)
    return entries, size


def check_directory(data: bytes, limits: ZipLimits) -> None:
    """Refuse an archive whose declared entry count or central directory is over the caps, before
    `zipfile` parses the directory (it builds one object per entry). The size cap also bounds a
    directory that holds more entries than its record declares."""
    entries, size = _directory_size(data)
    if entries > limits.max_files or size > limits.max_directory_bytes:
        raise PayloadTooLargeError(f"The zip holds more than {limits.max_files} entries.")


def unsafe_name(name: str) -> str | None:
    """Why a member name is refused, or None when it is a plain relative path."""
    if not name or "\x00" in name or "\\" in name:
        return "empty name, NUL or backslash"
    if name.startswith("/") or _DRIVE.match(name):
        return "absolute path"
    parts = name.rstrip("/").split("/")
    if any(p in ("", ".", "..") for p in parts):
        return "path traversal or empty path part"
    if len(name) > MAX_NAME_LENGTH or len(parts) > MAX_DEPTH:
        return "path too long or too deep"
    return None


def unsafe_entry(info: zipfile.ZipInfo) -> str | None:
    """Why a member is refused: unsafe name, encryption, or anything but a regular file or directory."""
    if reason := unsafe_name(info.filename):
        return reason
    if info.flag_bits & 0x1:
        return "encrypted entry"
    # no file-type bits (zips made by Python's zipfile, Windows tools) means a regular file
    kind = stat.S_IFMT(info.external_attr >> 16)
    if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
        return "symlink or special file"
    return None


def check_members(infos: list[zipfile.ZipInfo], limits: ZipLimits) -> list[zipfile.ZipInfo]:
    """The regular files of the archive, after count, declared-size and name checks."""
    if len(infos) > limits.max_files:
        raise PayloadTooLargeError(f"The zip holds more than {limits.max_files} entries.")
    seen: set[str] = set()
    files: list[zipfile.ZipInfo] = []
    for info in infos:
        if reason := unsafe_entry(info):
            raise ValidationError(f"Unsafe zip entry {info.filename!r}: {reason}.")
        if info.is_dir():
            continue
        key = info.filename.casefold()
        if key in seen:
            raise ValidationError(f"Duplicate zip entry {info.filename!r}.")
        seen.add(key)
        if info.file_size > limits.max_file_bytes:
            raise PayloadTooLargeError(f"{info.filename!r} is larger than {limits.max_file_bytes // (1024 * 1024)} MB.")
        files.append(info)
    if sum(i.file_size for i in files) > limits.max_total_bytes:
        raise PayloadTooLargeError(f"The zip expands to more than {limits.max_total_bytes // (1024 * 1024)} MB.")
    return files


def _copy_bounded(src: IO[bytes], target: Path, declared: int, budget: int) -> int:
    """Copy at most `declared` bytes and at most `budget`; more than that is a lying header (zip bomb)."""
    written = 0
    with target.open("xb") as out:
        while chunk := src.read(CHUNK):
            written += len(chunk)
            if written > declared or written > budget:
                raise PayloadTooLargeError("The zip expands beyond its declared size.")
            out.write(chunk)
    return written


def extract_zip(data: bytes, dest: Path, limits: ZipLimits = ZipLimits()) -> list[Path]:
    """Extract `data` into the existing directory `dest`; returns the files written.

    Refuses absolute paths, `..`, backslashes, symlinks and other non-regular entries, encrypted
    entries, duplicate names, and archives over the count or size caps (declared sizes are checked
    first, then the bytes actually read)."""
    root = dest.resolve()
    check_directory(data, limits)
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            files = check_members(archive.infolist(), limits)
            budget = limits.max_total_bytes
            written: list[Path] = []
            for info in files:
                target = (root / info.filename).resolve()
                if not target.is_relative_to(root):
                    raise ValidationError(f"Unsafe zip entry {info.filename!r}: outside the target folder.")
                target.parent.mkdir(parents=True, exist_ok=True)
                with archive.open(info) as src:
                    budget -= _copy_bounded(src, target, min(info.file_size, limits.max_file_bytes), budget)
                written.append(target)
            return written
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError, RuntimeError, OSError) as exc:
        raise ValidationError("The file is not a valid zip archive.") from exc
