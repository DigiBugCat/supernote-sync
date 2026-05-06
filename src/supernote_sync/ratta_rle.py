"""RATTA_RLE encoder for Supernote .note bitmap layers.

Inverse of `supernotelib.decoder.RattaRleX2Decoder` (the format Nomad uses).
Stream of (colorcode, length) byte pairs:

    length == 0xff           -> 16384 pixels (SPECIAL_LENGTH_MARKER)
    length & 0x80            -> "holder": next pair must use the same colorcode;
                                combined length = 1 + next_length + ((length&0x7f)+1<<7)
    length < 0x80            -> length + 1 pixels (1..128)

The X2 decoder maps reserved colorcodes through `COLORMAP` and treats every
other code as a literal grayscale passthrough. We build a 256-entry inverse
table at import time: for each pixel value 0..255, pick a colorcode that
decodes back to it (or to the nearest reachable value if it's a reserved
slot the decoder can't produce).
"""
from __future__ import annotations

# X2 decoder forward mapping (colorcode -> pixel value), per palette
# DEFAULT_COLORPALETTE: black=0x00, darkgray=0x9d, darkgray_compat=0x30,
# gray=0xc9, gray_compat=0x50, white=0xfe, transparent=0xff
_COLORMAP: dict[int, int] = {
    0x61: 0x00,  # BLACK
    0x62: 0xff,  # BACKGROUND (transparent)
    0x63: 0x30,  # DARK_GRAY_COMPAT
    0x64: 0x50,  # GRAY_COMPAT
    0x65: 0xfe,  # WHITE
    0x66: 0x00,  # MARKER_BLACK
    0x67: 0x30,  # MARKER_DARK_GRAY (compat path)
    0x68: 0x50,  # MARKER_GRAY (compat path)
    0x9D: 0x9d,  # DARK_GRAY (X2)
    0x9E: 0x9d,  # MARKER_DARK_GRAY (X2)
    0xC9: 0xc9,  # GRAY (X2)
    0xCA: 0xc9,  # MARKER_GRAY (X2)
}

SPECIAL_LENGTH_MARKER = 0xff
SPECIAL_LENGTH = 0x4000


def _build_inverse_table() -> list[int]:
    forward = [_COLORMAP.get(c, c) for c in range(256)]
    # First-seen colorcode wins (passthrough preferred when v == c, otherwise
    # whichever reserved code maps to v earliest)
    rev: dict[int, int] = {}
    for c in range(256):
        v = forward[c]
        if v not in rev:
            rev[v] = c

    inv: list[int] = [0] * 256
    for v in range(256):
        if v in rev:
            inv[v] = rev[v]
            continue
        # nearest reachable substitute
        for delta in range(1, 256):
            picked = False
            for vp in (v - delta, v + delta):
                if 0 <= vp < 256 and vp in rev:
                    inv[v] = rev[vp]
                    picked = True
                    break
            if picked:
                break
    return inv


_INV_TABLE = _build_inverse_table()


def pixel_to_colorcode(v: int) -> int:
    return _INV_TABLE[v]


def encode_runs(runs: list[tuple[int, int]]) -> bytes:
    out = bytearray()
    for color, length in runs:
        if length <= 0:
            continue
        while length >= SPECIAL_LENGTH:
            out.append(color)
            out.append(SPECIAL_LENGTH_MARKER)
            length -= SPECIAL_LENGTH
        while length > 0:
            chunk = min(length, 128)
            out.append(color)
            out.append(chunk - 1)
            length -= chunk
    return bytes(out)


def encode_bitmap(pixels: bytes, width: int, height: int) -> bytes:
    """Encode a row-major 8-bit grayscale bitmap as RATTA_RLE for the Nomad."""
    expected = width * height
    if len(pixels) != expected:
        raise ValueError(f"pixels has {len(pixels)} bytes, expected {expected}")
    if not pixels:
        return b""

    runs: list[tuple[int, int]] = []
    current = _INV_TABLE[pixels[0]]
    run_length = 1
    for i in range(1, len(pixels)):
        c = _INV_TABLE[pixels[i]]
        if c == current:
            run_length += 1
        else:
            runs.append((current, run_length))
            current = c
            run_length = 1
    runs.append((current, run_length))
    return encode_runs(runs)
