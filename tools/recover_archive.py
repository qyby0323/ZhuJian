"""Recover original Python 3.13 bytecode without executing the bundled app.

This uses only the standard library and can run under Python 3.12+.  The PYZ
table of contents contains basic marshal types; code objects are deliberately
never unmarshalled here.  Recovering bytecode does not recover source code.
Existing identical output files are reused; conflicting files are never replaced.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import marshal
from pathlib import Path
import struct
import sys
import zlib


COOKIE_MAGIC = b"MEI\x0c\x0b\x0a\x0b\x0e"
COOKIE_SIZE = 88
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
MAX_MODULE_BYTES = 32 * 1024 * 1024
# Explicit first-party inventory: never guess that a new dependency is app code.
APP_MODULES = frozenset("""
activation_mailbox app_meta audio auto_backup autoclicker backup_manager
clipboard_shelf collection_ui collection_workflow command_center completion_shelf
content_index convenience_ui core download_queue file_diagnostics floating_style
global_search hardware hardware_insights hotkey lan_transfer main media_planner_ui
music_features music_float plan_reminders plan_store planner_calendar privacy_vault
productivity_ui screen_tools search_integration settings single_instance
sync_protocol system_features system_ui temp_shelf tray ui ui_preferences usage
utilities windows_capture work_scenes
""".split())


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def checked_slice(data: bytes, start: int, size: int, label: str) -> bytes:
    if start < 0 or size < 0 or start + size > len(data):
        raise ValueError(f"{label}: invalid archive bounds")
    return data[start:start + size]


def inflate(data: bytes, expected_size: int | None = None) -> bytes:
    if expected_size is not None and expected_size > MAX_MODULE_BYTES:
        raise ValueError("Uncompressed module exceeds recovery size limit")
    inflater = zlib.decompressobj()
    raw = inflater.decompress(data, MAX_MODULE_BYTES + 1)
    if len(raw) > MAX_MODULE_BYTES or inflater.unconsumed_tail:
        raise ValueError("Uncompressed module exceeds recovery size limit")
    if not inflater.eof or inflater.unused_data:
        raise ValueError("Invalid or trailing compressed module data")
    if expected_size is not None and len(raw) != expected_size:
        raise ValueError("Module length differs from archive metadata")
    return raw


def parse_carchive(data: bytes) -> tuple[dict, list[dict]]:
    cookie_offset = data.rfind(COOKIE_MAGIC)
    if cookie_offset < 0:
        raise ValueError("PyInstaller CArchive cookie was not found")
    cookie = checked_slice(data, cookie_offset, COOKIE_SIZE, "CArchive cookie")
    package_size, toc_offset, toc_size, python_version = struct.unpack("!4I", cookie[8:24])
    archive_start = cookie_offset + COOKIE_SIZE - package_size
    if archive_start < 0 or toc_offset + toc_size > package_size - COOKIE_SIZE:
        raise ValueError("Invalid CArchive package or TOC bounds")
    toc = checked_slice(data, archive_start + toc_offset, toc_size, "CArchive TOC")
    entries = []
    position = 0
    while position < len(toc):
        header = checked_slice(toc, position, 18, "CArchive entry")
        length, offset, compressed_size, raw_size, flag, kind = struct.unpack("!4IBc", header)
        if length < 19 or flag not in (0, 1):
            raise ValueError("Invalid CArchive TOC entry")
        raw_name = checked_slice(toc, position + 18, length - 18, "CArchive entry name")
        name = raw_name.rstrip(b"\0").decode("utf-8")
        if offset + compressed_size > toc_offset:
            raise ValueError(f"CArchive entry overlaps TOC: {name}")
        entries.append({"name": name, "type": kind.decode("ascii"), "offset": offset,
                        "compressed_size": compressed_size, "raw_size": raw_size,
                        "compressed": bool(flag)})
        position += length
    metadata = {"python_version": python_version,
                "python_library": cookie[24:88].rstrip(b"\0").decode("ascii"),
                "archive_offset": archive_start, "package_size": package_size,
                "cookie_offset": cookie_offset}
    return metadata, entries


def carchive_payload(data: bytes, metadata: dict, entry: dict) -> bytes:
    payload = checked_slice(data, metadata["archive_offset"] + entry["offset"],
                            entry["compressed_size"], entry["name"])
    if entry["compressed"]:
        return inflate(payload, entry["raw_size"])
    if len(payload) != entry["raw_size"]:
        raise ValueError("Uncompressed CArchive length mismatch")
    return payload


def parse_pyz(data: bytes) -> tuple[bytes, list[tuple[str, tuple[int, int, int]]]]:
    if len(data) < 12 or data[:4] != b"PYZ\0":
        raise ValueError("Invalid PYZ header")
    magic = data[4:8]
    toc_offset = struct.unpack("!I", data[8:12])[0]
    if not 12 <= toc_offset < len(data):
        raise ValueError("Invalid PYZ TOC offset")
    # Only the basic-type table is decoded.  No code objects are decoded/executed.
    toc = marshal.loads(data[toc_offset:])
    if isinstance(toc, dict):
        toc = list(toc.items())
    if not isinstance(toc, list) or len(toc) > 10000:
        raise ValueError("Unexpected PYZ TOC format")
    seen = set()
    result = []
    for item in toc:
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError("Unexpected PYZ TOC item")
        name, record = item
        if not isinstance(name, str) or name in seen:
            raise ValueError("Invalid or duplicate PYZ module name")
        if not isinstance(record, tuple) or len(record) != 3 or not all(type(v) is int for v in record):
            raise ValueError("Unexpected PYZ module record")
        kind, offset, size = record
        if kind not in (0, 1, 2, 3) or offset < 0 or size < 0 or offset + size > toc_offset:
            raise ValueError(f"Invalid PYZ module bounds: {name}")
        seen.add(name)
        result.append((name, record))
    return magic, result


def safe_module_path(name: str, package: bool = False) -> Path:
    parts = name.split(".")
    if not all(part.isidentifier() and part not in (".", "..") for part in parts):
        raise ValueError(f"Unsafe module name: {name}")
    return Path(*parts, "__init__") if package else Path(*parts)


def save_identical_or_new(path: Path, data: bytes) -> None:
    """Never delete or replace existing user files, including on repeated runs."""
    if path.exists():
        if not path.is_file() or path.read_bytes() != data:
            raise FileExistsError(f"Refusing to replace a different existing file: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def recover(executable: Path, destination: Path) -> dict:
    if executable.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Executable exceeds recovery size limit")
    data = executable.read_bytes()
    metadata, entries = parse_carchive(data)
    pyz_entries = [entry for entry in entries if entry["type"] == "z"]
    if len(pyz_entries) != 1:
        raise ValueError("Expected exactly one PYZ archive")
    pyz = carchive_payload(data, metadata, pyz_entries[0])
    magic, modules = parse_pyz(pyz)
    # A timestamp-based .pyc header: source timestamp and length are unknown/zero.
    pyc_header = magic + struct.pack("<III", 0, 0, 0)
    outputs: list[tuple[Path, bytes]] = [(Path("PYZ.pyz"), pyz)]
    recovered = []
    for name, (kind, offset, size) in modules:
        if name.split(".")[0] not in APP_MODULES:
            continue
        if kind not in (0, 1):
            raise ValueError(f"Unexpected first-party module type: {name}")
        raw = inflate(checked_slice(pyz, offset, size, name))
        module_path = safe_module_path(name, kind == 1)
        raw_path = Path("bytecode") / module_path.with_suffix(".marshal")
        pyc_path = Path("bytecode") / module_path.with_suffix(".pyc")
        outputs.extend(((raw_path, raw), (pyc_path, pyc_header + raw)))
        recovered.append({"name": name, "package": kind == 1, "raw_size": len(raw),
                          "marshal_sha256": sha256(raw), "marshal": raw_path.as_posix(),
                          "pyc": pyc_path.as_posix()})
    for entry in entries:
        if entry["type"] not in ("s", "m", "M"):
            continue
        raw = carchive_payload(data, metadata, entry)
        module_path = safe_module_path(entry["name"])
        outputs.extend(((Path("carchive") / module_path.with_suffix(".marshal"), raw),
                        (Path("carchive") / module_path.with_suffix(".pyc"), pyc_header + raw)))
    manifest = {"format_version": 1, "executable": executable.name,
                "executable_sha256": sha256(data), "executable_size": len(data),
                "source_code_recovered": False, "application_executed": False,
                "archive": metadata, "pyc_magic_hex": magic.hex(),
                "pyz_sha256": sha256(pyz), "pyz_module_count": len(modules),
                "recovered_application_module_count": len(recovered),
                "application_modules": recovered, "carchive_entries": entries,
                "pyz_modules": [{"name": name, "type": record[0], "offset": record[1],
                                 "compressed_size": record[2]} for name, record in modules],
                "usage": {"runtime": "CPython 3.13 matching the bundled python313.dll",
                          "inspection": "With Python 3.13: marshal.loads(raw_marshal_bytes), then dis.dis(code). Do not exec the result for inspection.",
                          "loading": "Python 3.13 can load recovered .pyc files; original _internal dependencies and app startup conventions are still required.",
                          "limitation": "Bytecode preserves compiled behavior, not editable original source, comments or original tests."}}
    outputs.append((Path("manifest.json"), (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8")))
    # Preflight every path before writing, preventing partial conflicting reruns.
    root = destination.resolve()
    for relative, content in outputs:
        target = (root / relative).resolve()
        if not target.is_relative_to(root):
            raise ValueError("Recovery output escapes selected destination")
        if target.exists() and (not target.is_file() or target.read_bytes() != content):
            raise FileExistsError(f"Refusing to replace a different existing file: {target}")
    for relative, content in outputs:
        save_identical_or_new(root / relative, content)
    return manifest


def main() -> int:
    project = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--executable", type=Path, default=project / "众妙之门.exe")
    parser.add_argument("--output", type=Path, default=project / "recovery")
    args = parser.parse_args()
    try:
        manifest = recover(args.executable, args.output)
    except (OSError, ValueError, EOFError, struct.error, zlib.error) as error:
        print(f"Recovery failed: {error}", file=sys.stderr)
        return 1
    print(f"Recovered {manifest['recovered_application_module_count']} application bytecode modules; "
          f"Python {manifest['archive']['python_version']}; manifest: {args.output / 'manifest.json'}")
    print("Original executable was read only. No application code was executed. No files were deleted.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
