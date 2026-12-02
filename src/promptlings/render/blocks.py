"""Compact block-character sprites, in the style of Claude Code's own mascot.

Each terminal cell holds a 2x2 grid of sub-pixels drawn with the Unicode quadrant
characters (▘▝▀▖▌▞▛▗▚▐▜▄▙▟█). Terminal cells are about twice as tall as they
are wide, so one sub-pixel covers one sprite column and two sprite rows. That
keeps pixels square and turns the 32x32 sprite into roughly 15 columns by 7
lines.

With color, each cell gets a foreground color for its "on" sub-pixels and either
a second color or the terminal's own background for the rest (24-bit ANSI).
Without color, opaque pixels are "on" and eyes and dark interior details become
holes, which gives a crisp silhouette for chat.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import List, Optional, Sequence, Tuple

from .. import sprites

QUADS = " ▘▝▀▖▌▞▛▗▚▐▜▄▙▟█"  # index = TL + 2*TR + 4*BL + 8*BR
RESET = "\x1b[0m"
_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
Grid = List[List[Optional[str]]]


def _rgb(color: str) -> Tuple[int, int, int]:
    r, g, b = sprites.parse_hex(color)[:3]
    return r, g, b


def _dist(a: str, b: str) -> int:
    return sum((x - y) ** 2 for x, y in zip(_rgb(a), _rgb(b)))


def _luma(color: str) -> float:
    r, g, b = _rgb(color)
    return 0.3 * r + 0.59 * g + 0.11 * b


def _crop(grid: Grid) -> Grid:
    pts = [(x, y) for y, row in enumerate(grid) for x, c in enumerate(row) if c is not None]
    if not pts:
        return [[None]]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return [row[min(xs):max(xs) + 1] for row in grid[min(ys):max(ys) + 1]]


def subpixels(appearance: dict) -> Grid:
    """Sprite rows merged in pairs (eyes win, then the darker colour), cropped."""
    grid = sprites.compose(appearance)
    eyes = sprites.eye_points(appearance)
    out: Grid = []
    for y in range(0, len(grid), 2):
        row: List[Optional[str]] = []
        for x in range(len(grid[0])):
            pair = [(grid[yy][x], (x, yy) in eyes) for yy in (y, y + 1) if yy < len(grid)]
            colored = [(c, is_eye) for c, is_eye in pair if c is not None]
            if not colored:
                row.append(None)
                continue
            eye = [c for c, is_eye in colored if is_eye]
            row.append(eye[0] if eye else min((c for c, _ in colored), key=_luma))
        out.append(row)
    return _crop(out)


def _cell(colors: Sequence[Optional[str]]) -> Tuple[int, Optional[str], Optional[str]]:
    """(quadrant index, fg, bg) for four sub-pixels TL, TR, BL, BR (None = transparent)."""
    opaque = [c for c in colors if c is not None]
    if not opaque:
        return 0, None, None
    counts = Counter(opaque)
    fg = counts.most_common(1)[0][0]
    if len(opaque) < 4:  # the terminal background shows through the empty sub-pixels
        return sum(1 << i for i, c in enumerate(colors) if c is not None), fg, None
    if len(counts) == 1:
        return 15, fg, None
    bg = max(counts, key=lambda c: (_dist(c, fg), counts[c]))
    mask = sum(1 << i for i, c in enumerate(colors) if _dist(c, fg) <= _dist(c, bg))
    return mask, fg, bg


def _ansi(fg: Optional[str], bg: Optional[str]) -> str:
    codes = []
    if fg:
        codes.append("38;2;%d;%d;%d" % _rgb(fg))
    if bg:
        codes.append("48;2;%d;%d;%d" % _rgb(bg))
    return f"\x1b[{';'.join(codes)}m" if codes else ""


def lines(appearance: dict, color: bool = True) -> List[str]:
    """The sprite as text lines (with ANSI codes when ``color``)."""
    px = subpixels(appearance)
    if not color:
        px = _holes(px, appearance)
    h, w = len(px), len(px[0])

    def at(x: int, y: int) -> Optional[str]:
        return px[y][x] if y < h and x < w else None

    out = []
    for cy in range(0, h, 2):
        cells = []
        for cx in range(0, w, 2):
            quad = [at(cx, cy), at(cx + 1, cy), at(cx, cy + 1), at(cx + 1, cy + 1)]
            if not color:
                cells.append((None, None, QUADS[sum(1 << i for i, c in enumerate(quad) if c is not None)]))
                continue
            mask, fg, bg = _cell(quad)
            cells.append((None, None, " ") if mask == 0 and bg is None else (fg, bg, QUADS[mask]))
        out.append(_join(cells) if color else "".join(ch for _, _, ch in cells).rstrip())
    return out


def _join(cells: List[Tuple[Optional[str], Optional[str], str]]) -> str:
    """Emit an escape code only when the colours change (keeps hook messages small)."""
    parts, style = [], (None, None)
    for fg, bg, ch in cells:
        if (fg, bg) != style:
            parts.append(RESET if style != (None, None) else "")
            parts.append(_ansi(fg, bg))
            style = (fg, bg)
        parts.append(ch)
    if style != (None, None):
        parts.append(RESET)
    return "".join(parts)


def _holes(px: Grid, appearance: dict) -> Grid:
    """Monochrome: dark pixels fully inside the body become holes (eyes, mouth)."""
    h, w = len(px), len(px[0])
    out: Grid = [row[:] for row in px]
    for y in range(h):
        for x in range(w):
            c = px[y][x]
            if c is None or _luma(c) >= 70:
                continue
            inside = all(0 <= x + dx < w and 0 <= y + dy < h and px[y + dy][x + dx] is not None
                         for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)))
            if inside:
                out[y][x] = None
    return out


def visible_len(text: str) -> int:
    return len(_ANSI_RE.sub("", text))


def render(appearance: dict, color: bool = True) -> str:
    return "\n".join(lines(appearance, color))


def width(appearance: dict) -> int:
    px = subpixels(appearance)
    return (len(px[0]) + 1) // 2


def gallery(items: Sequence[Tuple[str, dict]], columns: int = 3, gap: int = 3,
            color: bool = True) -> str:
    """Several creatures side by side (bottom-aligned), each with a label underneath."""
    blocks = []
    for label, look in items:
        art = lines(look, color)
        w = max(width(look), len(label))
        blocks.append(([a + " " * (w - visible_len(a)) for a in art], label.ljust(w), w))
    out: List[str] = []
    for i in range(0, len(blocks), columns):
        chunk = blocks[i:i + columns]
        height = max(len(art) for art, _, _ in chunk)
        for r in range(height):
            row = []
            for art, _, w in chunk:
                offset = r - (height - len(art))
                row.append(art[offset] if offset >= 0 else " " * w)
            out.append((" " * gap).join(row).rstrip())
        out.append((" " * gap).join(label for _, label, _ in chunk).rstrip())
        out.append("")
    return "\n".join(out).rstrip()
