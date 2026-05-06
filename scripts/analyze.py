"""Inspect a .note file's structure to study TEXTLAYER encoding.

Usage:
    uv run python scripts/analyze.py inspect path/to/file.note
    uv run python scripts/analyze.py diff path/to/a.note path/to/b.note
    uv run python scripts/analyze.py textlayer-diff path/to/a.note path/to/b.note

`inspect` dumps a JSON view of every page including the raw bytes of
TEXTLAYER (and any other key supernotelib doesn't recognize), with
heuristic candidates pre-extracted (printable strings, canvas-range
i32s, plausible f32s, nested length-prefixed sub-blocks).

`diff` runs `inspect` on both files and shows the unified textual diff.

`textlayer-diff` does a byte-precise hex+ASCII diff of just the
TEXTLAYER blocks page-by-page — useful for spotting exactly where
the encoded text/position bytes live across paired test files.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import struct
import sys
from pathlib import Path
from typing import Any

import supernotelib as sn
from supernotelib import fileformat

LENGTH_FIELD_SIZE = fileformat.LENGTH_FIELD_SIZE
KV_PATTERN = re.compile(r"<([^:<>]+):(.*?)>", re.DOTALL)

# Per walnut356 RE writeup: Nomad canvas is 11864 × 15819 (10-µm units).
CANVAS_X_MAX = 11864
CANVAS_Y_MAX = 15819
# Pixel dimensions also referenced: 1404 × 1872.
PIXEL_X_MAX = 1404
PIXEL_Y_MAX = 1872


def parse_kv(text: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for m in KV_PATTERN.finditer(text):
        k, v = m.group(1), m.group(2)
        if k in out:
            if not isinstance(out[k], list):
                out[k] = [out[k]]
            out[k].append(v)
        else:
            out[k] = v
    return out


def read_block_at(fobj, address: int) -> bytes:
    """Read a length-prefixed block starting at `address`."""
    if address <= 0:
        return b""
    fobj.seek(address)
    length = int.from_bytes(fobj.read(LENGTH_FIELD_SIZE), "little")
    return fobj.read(length)


def explore_block(fobj, address: int, depth: int = 0, max_depth: int = 3) -> dict[str, Any]:
    """Read the block at `address` and try to interpret it both as raw bytes
    and as KV pairs. If KV parsing yields more addresses, recurse."""
    if address <= 0 or depth > max_depth:
        return {"address": address, "skipped": True}
    raw = read_block_at(fobj, address)
    info: dict[str, Any] = {
        "address": address,
        "length": len(raw),
        "hex_first_256": raw[:256].hex(),
        "hex_last_64": raw[-64:].hex() if len(raw) > 64 else None,
    }
    try:
        text = raw.decode("utf-8")
        kv = parse_kv(text)
        if kv:
            info["kv"] = kv
            info["raw_text"] = text if len(text) <= 4096 else text[:4096] + "...<truncated>"
            # follow numeric values (likely sub-block addresses)
            children: dict[str, Any] = {}
            for k, v in kv.items():
                if isinstance(v, str) and v.isdigit():
                    addr = int(v)
                    if 0 < addr < 2**31:
                        children[k] = explore_block(fobj, addr, depth + 1, max_depth)
            if children:
                info["children"] = children
        else:
            info["raw_text"] = text if all(c.isprintable() or c in "\r\n\t" for c in text[:200]) else None
    except UnicodeDecodeError:
        info["raw_text"] = None
    return info


# Page-level keys that supernotelib already handles (we focus on the rest)
KNOWN_PAGE_KEYS = {
    "MAINLAYER", "BGLAYER", "LAYER1", "LAYER2", "LAYER3",
    "TOTALPATH", "RECOGNTEXT", "RECOGNFILE", "RECOGNSTATUS",
    "PAGEID", "PAGESTYLE", "PAGESTYLEHASH", "ORIENTATION",
    "LAYERINFO", "LAYERSEQ", "MAINLAYERINFO", "STYLEHASH",
}


def inspect_file(path: Path) -> dict[str, Any]:
    notebook = sn.load_notebook(str(path))
    md = notebook.get_metadata()
    out: dict[str, Any] = {
        "path": str(path),
        "size_bytes": path.stat().st_size,
        "total_pages": notebook.get_total_pages(),
        "width": notebook.get_width(),
        "height": notebook.get_height(),
        "type": notebook.get_type(),
        "fileid": notebook.get_fileid(),
        "is_realtime_recognition": notebook.is_realtime_recognition(),
        "metadata_summary": json.loads(md.to_json()) if md else None,
        "pages": [],
    }

    with open(path, "rb") as fobj:
        for i in range(notebook.get_total_pages()):
            page = notebook.get_page(i)
            content = page.get_content() or {}
            page_info: dict[str, Any] = {
                "index": i,
                "all_keys": sorted(content.keys()),
                "kv": dict(content),
                "unknown_keys": {},
            }
            for key, value in content.items():
                if key in KNOWN_PAGE_KEYS:
                    continue
                if isinstance(value, str) and value.isdigit():
                    addr = int(value)
                    if 0 < addr < 2**31:
                        page_info["unknown_keys"][key] = explore_block(fobj, addr)
                        continue
                page_info["unknown_keys"][key] = {"raw_value": value}
            out["pages"].append(page_info)
    return out


def diff_files(a: Path, b: Path) -> str:
    info_a = inspect_file(a)
    info_b = inspect_file(b)
    txt_a = json.dumps(info_a, indent=2, sort_keys=True, default=str).splitlines()
    txt_b = json.dumps(info_b, indent=2, sort_keys=True, default=str).splitlines()
    return "\n".join(difflib.unified_diff(txt_a, txt_b, fromfile=str(a), tofile=str(b), lineterm=""))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_inspect = sub.add_parser("inspect", help="Dump structure of one .note file")
    p_inspect.add_argument("file", type=Path)

    p_diff = sub.add_parser("diff", help="Diff structure between two .note files")
    p_diff.add_argument("a", type=Path)
    p_diff.add_argument("b", type=Path)

    args = ap.parse_args(argv)

    if args.cmd == "inspect":
        print(json.dumps(inspect_file(args.file), indent=2, default=str))
    elif args.cmd == "diff":
        print(diff_files(args.a, args.b))
    return 0


if __name__ == "__main__":
    sys.exit(main())
