"""Build zip archives in memory for the pack tests."""

import io
import zipfile


def make_zip(entries: dict[str, bytes | tuple[bytes, int]], compression: int = zipfile.ZIP_STORED) -> bytes:
    """name -> content, or (content, unix mode) for special files."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression) as archive:
        for name, value in entries.items():
            content, mode = value if isinstance(value, tuple) else (value, 0)
            info = zipfile.ZipInfo(name)
            info.external_attr = mode << 16
            archive.writestr(info, content, compress_type=compression)
    return buffer.getvalue()
