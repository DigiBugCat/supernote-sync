"""Build a .note file containing typed text by patching a template fixture.

We replace the template's MAINLAYER LAYERBITMAP with a freshly-rendered
text bitmap and shift every offset in the file that pointed past the
old bitmap.

The challenge: offsets are encoded as decimal-without-padding, so when
a value's digit count changes (e.g. 9999 -> 10000) its enclosing kv
block grows, which shifts every later block's address. We solve this
as a fixed point: compute per-block growth from per-target deltas,
which depend on per-block growth. Iterate until stable.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import supernotelib as sn
from PIL import Image, ImageDraw, ImageFont

from .ratta_rle import encode_bitmap

PAGE_W = 1404
PAGE_H = 1872
LEN_SIZE = 4
KV_PATTERN = re.compile(rb"<([^:<>]+):([^<>]*)>", re.DOTALL)


def render_text_bitmap(
    text: str,
    position: tuple[int, int] = (100, 100),
    font_path: str | None = None,
    font_size: int = 36,
    page_w: int = PAGE_W,
    page_h: int = PAGE_H,
) -> tuple[bytes, tuple[int, int, int, int]]:
    img = Image.new("L", (page_w, page_h), color=0xff)
    draw = ImageDraw.Draw(img)
    if font_path is None:
        for c in [
            "/System/Library/Fonts/Helvetica.ttc",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        ]:
            if Path(c).exists():
                font_path = c
                break
    font = ImageFont.truetype(font_path, font_size) if font_path else ImageFont.load_default()
    spacing = int(font_size * 0.4)
    draw.multiline_text(position, text, fill=0x00, font=font, spacing=spacing)
    bbox = draw.multiline_textbbox(position, text, font=font, spacing=spacing)
    return img.tobytes(), (int(bbox[0]), int(bbox[1]), int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1]))


def _read_block(buf: bytes, addr: int) -> tuple[int, bytes]:
    length = int.from_bytes(buf[addr : addr + LEN_SIZE], "little")
    return length, buf[addr + LEN_SIZE : addr + LEN_SIZE + length]


def _enumerate_post_threshold(template: bytes, threshold: int) -> list[int]:
    nb = sn.load_notebook(_write_temp(template))
    md = json.loads(nb.get_metadata().to_json())
    addrs: set[int] = set()
    page = md["__pages__"][0]
    for k in ("MAINLAYER", "BGLAYER", "RECOGNFILE", "TOTALPATH"):
        v = page.get(k, "0")
        if v and v != "0":
            n = int(v)
            if n >= threshold:
                addrs.add(n)
    for k, v in md["__footer__"].items():
        if isinstance(v, str) and v.isdigit():
            n = int(v)
            if n >= threshold:
                addrs.add(n)
    footer_addr = int.from_bytes(template[-LEN_SIZE:], "little")
    if footer_addr >= threshold:
        addrs.add(footer_addr)
    return sorted(addrs)


def _write_temp(buf: bytes) -> str:
    import tempfile
    f = tempfile.NamedTemporaryFile(suffix=".note", delete=False)
    f.write(buf)
    f.close()
    return f.name


def _patch_block_with_delta_fn(block: bytes, threshold: int, delta_fn) -> bytes:
    """delta_fn(target_addr) -> shift to apply to that target."""
    def repl(m: re.Match[bytes]) -> bytes:
        key, val = m.group(1), m.group(2)
        if val.isdigit():
            n = int(val)
            if n >= threshold:
                val = str(n + delta_fn(n)).encode()
        return b"<" + key + b":" + val + b">"
    return KV_PATTERN.sub(repl, block)


def synthesize_textbox_note(
    text: str,
    template_path: Path,
    out_path: Path,
    position: tuple[int, int] = (100, 100),
    font_size: int = 36,
) -> Path:
    template = template_path.read_bytes()
    nb = sn.load_notebook(str(template_path))
    md = json.loads(nb.get_metadata().to_json())
    page = md["__pages__"][0]

    bitmap_addr = int(page["__layers__"][0]["LAYERBITMAP"])
    old_bitmap_len = int.from_bytes(template[bitmap_addr : bitmap_addr + LEN_SIZE], "little")
    old_bitmap_block_end = bitmap_addr + LEN_SIZE + old_bitmap_len
    threshold = old_bitmap_block_end

    # Render new bitmap
    pixels, text_bbox = render_text_bitmap(text, position=position, font_size=font_size)
    new_bitmap_data = encode_bitmap(pixels, PAGE_W, PAGE_H)
    new_bitmap_block = len(new_bitmap_data).to_bytes(LEN_SIZE, "little") + new_bitmap_data
    initial_delta = len(new_bitmap_block) - (LEN_SIZE + old_bitmap_len)

    # Update DISABLE in page metadata block (in-place, before iteration)
    page1_addr = int(md["__footer__"]["PAGE1"])
    page1_len, page1_block = _read_block(template, page1_addr)
    new_disable = f"{text_bbox[0]},{text_bbox[1]},{text_bbox[2]},{text_bbox[3]}|".encode()
    page1_block_with_new_disable = re.sub(
        rb"<DISABLE:[^>]*>", b"<DISABLE:" + new_disable + b">", page1_block
    )
    if len(page1_block_with_new_disable) != len(page1_block):
        # rebuild template with patched page metadata block; this changes length
        template = (
            template[:page1_addr]
            + len(page1_block_with_new_disable).to_bytes(LEN_SIZE, "little")
            + page1_block_with_new_disable
            + template[page1_addr + LEN_SIZE + page1_len :]
        )
        # disable change shifts blocks AFTER page1 — but in our fixtures the
        # only thing after page1 is the footer block + tail + ptr. Update them.
        disable_delta = len(page1_block_with_new_disable) - len(page1_block)
        # adjust footer pointer too
        old_ptr = int.from_bytes(template[-LEN_SIZE:], "little")
        if old_ptr > page1_addr:
            new_ptr = old_ptr + disable_delta
            template = template[:-LEN_SIZE] + new_ptr.to_bytes(LEN_SIZE, "little")
    else:
        template = (
            template[:page1_addr]
            + len(page1_block_with_new_disable).to_bytes(LEN_SIZE, "little")
            + page1_block_with_new_disable
            + template[page1_addr + LEN_SIZE + page1_len :]
        )

    # Re-load metadata from patched template
    nb = sn.load_notebook(_write_temp(template))
    md = json.loads(nb.get_metadata().to_json())

    # Enumerate every post-threshold block address (in original template space)
    block_addrs = _enumerate_post_threshold(template, threshold)
    template_footer_addr = int.from_bytes(template[-LEN_SIZE:], "little")

    # Read original blocks
    blocks: dict[int, bytes] = {}
    for a in block_addrs:
        _, content = _read_block(template, a)
        blocks[a] = content

    # Fixed point: compute each block's growth, given an estimate of the
    # cumulative growth at every position.
    growths: dict[int, int] = {a: 0 for a in block_addrs}

    def cum_growth_before(addr: int, growths_state: dict[int, int]) -> int:
        return sum(g for a, g in growths_state.items() if a < addr)

    def target_delta(target_addr: int, growths_state: dict[int, int]) -> int:
        if target_addr < threshold:
            return 0
        return initial_delta + cum_growth_before(target_addr, growths_state)

    for _ in range(20):
        new_growths: dict[int, int] = {}
        for a in block_addrs:
            patched = _patch_block_with_delta_fn(
                blocks[a], threshold, lambda t: target_delta(t, growths)
            )
            new_growths[a] = len(patched) - len(blocks[a])
        if new_growths == growths:
            break
        growths = new_growths
    else:
        raise RuntimeError("synthesize: convergence failed")

    # Now lay out the final file
    out = bytearray(template[:bitmap_addr] + new_bitmap_block)
    cursor_template = old_bitmap_block_end  # next byte to copy from template
    for a in block_addrs:
        # copy any bytes between previous block and this one (e.g. "tail" string)
        out += template[cursor_template:a]
        # write patched block
        patched = _patch_block_with_delta_fn(
            blocks[a], threshold, lambda t: target_delta(t, growths)
        )
        out += len(patched).to_bytes(LEN_SIZE, "little") + patched
        cursor_template = a + LEN_SIZE + len(blocks[a])
    # copy any trailing bytes (e.g. "tail" string between last block and footer pointer)
    out += template[cursor_template:-LEN_SIZE]

    # New footer pointer = new address of the footer block
    new_footer_addr = template_footer_addr + initial_delta + cum_growth_before(template_footer_addr, growths)
    out += new_footer_addr.to_bytes(LEN_SIZE, "little")

    out_path.write_bytes(bytes(out))
    return out_path
