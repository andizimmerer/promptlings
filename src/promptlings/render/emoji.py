"""Emoji-square rendering for agent chat (Claude Code / Codex markdown).

The 32x32 sprite is quantized per pixel to the twelve colours chat can show
(nine squares plus the pink / light-blue / grey hearts), downsampled 2x2 -> 1
(mode of the block, transparent only when it dominates) and cropped. Eyes become
round dots (⚫🔵…) so they read as eyes.

Transparent cells default to U+3000 (an invisible, emoji-wide space). That needs
a fenced code block, since chat UIs trim leading whitespace elsewhere;
``bg="auto"`` falls back to a ⬛ / ⬜ background square for those places.
"""

from __future__ import annotations

import math
from collections import Counter
from typing import Dict, List, Optional, Sequence, Tuple

from .. import sprites

SQUARES: Tuple[Tuple[str, Tuple[int, int, int]], ...] = (
    ("🟥", (221, 46, 68)),
    ("🟧", (244, 144, 12)),
    ("🟨", (253, 203, 88)),
    ("🟩", (120, 177, 89)),
    ("🟦", (85, 172, 238)),
    ("🟪", (170, 142, 214)),
    ("🟫", (193, 105, 79)),
    ("⬛", (49, 55, 61)),
    ("⬜", (230, 231, 232)),
    # Unicode 15 hearts add the colours squares lack (pink, light blue, grey).
    ("🩷", (247, 140, 190)),
    ("🩵", (130, 205, 245)),
    ("🩶", (155, 160, 168)),
)
BLACK, WHITE = "⬛", "⬜"
BLANK = "\u3000"  # ideographic space: as wide as an emoji, invisible (needs a code block)
# Eyes are drawn as round dots so they read as eyes, not as more body.
EYE_DOTS = {"🟥": "🔴", "🟧": "🟠", "🟨": "🟡", "🟩": "🟢", "🟦": "🔵", "🟪": "🟣", "🟫": "🟤",
            "⬛": "⚫", "⬜": "⚪", "🩷": "🟣", "🩵": "🔵", "🩶": "⚫"}


def _oklab(rgb: Sequence[int]) -> Tuple[float, float, float]:
    """sRGB -> OKLab (perceptually uniform, well behaved for blues)."""

    def lin(c: float) -> float:
        c /= 255.0
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (lin(c) for c in rgb[:3])
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
    )


_SQUARE_LAB = [(sq, _oklab(rgb)) for sq, rgb in SQUARES]
_cache: Dict[str, str] = {}


def _distance(p: Tuple[float, float, float], q: Tuple[float, float, float]) -> float:
    """OKLab distance split into lightness / chroma / hue terms.

    Chroma is weighted heavily: with only nine targets, a saturated
    mid-tone (an orange fox) must stay saturated rather than drift to the
    nearest-lightness brown; greys fall through to black/white/purple.
    """
    c1, c2 = math.hypot(p[1], p[2]), math.hypot(q[1], q[2])
    dh2 = max(0.0, (p[1] - q[1]) ** 2 + (p[2] - q[2]) ** 2 - (c1 - c2) ** 2)
    return (p[0] - q[0]) ** 2 + 6.0 * (c1 - c2) ** 2 + 2.0 * dh2


def nearest(color: str) -> str:
    """Nearest emoji square to a hex colour."""
    if color not in _cache:
        lab = _oklab(sprites.parse_hex(color))
        _cache[color] = min(_SQUARE_LAB, key=lambda item: _distance(lab, item[1]))[0]
    return _cache[color]


def to_squares(appearance: dict, scale: int = 2) -> List[List[Optional[str]]]:
    """Quantized + downsampled grid of squares (None = transparent), cropped."""
    grid = sprites.compose(appearance)
    eyes = sprites.eye_points(appearance)
    n = len(grid)
    out: List[List[Optional[str]]] = []
    for by in range(0, n, scale):
        row: List[Optional[str]] = []
        for bx in range(0, n, scale):
            cells = [(x, y) for y in range(by, min(n, by + scale)) for x in range(bx, min(n, bx + scale))]
            colored = [(p, grid[p[1]][p[0]]) for p in cells if grid[p[1]][p[0]] is not None]
            if len(colored) * 2 < len(cells):  # transparent dominates
                row.append(None)
                continue
            eye_px = [c for p, c in colored if p in eyes]
            if eye_px and len(eye_px) * 4 >= len(cells):
                row.append(EYE_DOTS[nearest(eye_px[0])])
                continue
            counts = Counter(nearest(c) for _, c in colored)
            top = max(counts.values())
            winners = [sq for sq, k in counts.items() if k == top]
            # on ties prefer fill colours over the dark outline
            winners.sort(key=lambda sq: (sq == BLACK, [s for s, _ in SQUARES].index(sq)))
            row.append(winners[0])
        out.append(row)
    return _crop(out)


def _crop(g: List[List[Optional[str]]]) -> List[List[Optional[str]]]:
    pts = [(x, y) for y, r in enumerate(g) for x, c in enumerate(r) if c is not None]
    if not pts:
        return [[None]]
    x0 = min(p[0] for p in pts)
    x1 = max(p[0] for p in pts)
    y0 = min(p[1] for p in pts)
    y1 = max(p[1] for p in pts)
    return [r[x0:x1 + 1] for r in g[y0:y1 + 1]]


def pick_background(squares: List[List[Optional[str]]]) -> str:
    counts = Counter(c for r in squares for c in r if c is not None)
    return WHITE if counts.get(BLACK, 0) > counts.get(WHITE, 0) else BLACK


def gallery(items: Sequence[Tuple[str, dict]], columns: int = 3, bg: str = BLANK) -> str:
    """Several creatures side by side, bottom-aligned, each with a label above."""
    grids = [(label, to_squares(look)) for label, look in items]
    out: List[str] = []
    for i in range(0, len(grids), columns):
        chunk = grids[i:i + columns]
        height = max(len(g) for _, g in chunk)
        widths = [max(len(g[0]), (len(label) + 1) // 2) for label, g in chunk]
        out.append("  ".join(label.ljust(2 * w) for (label, _), w in zip(chunk, widths)).rstrip())
        for r in range(height):
            cells = []
            for (_, g), w in zip(chunk, widths):
                offset = r - (height - len(g))
                row = g[offset] if offset >= 0 else []
                cells.append("".join(c or bg for c in row) + bg * (w - len(row)))
            out.append(bg.join(cells).rstrip(BLANK + " "))
        out.append("")
    return "\n".join(out).rstrip()


def render(appearance: dict, bg: str = BLANK) -> str:
    """Creature as lines of emoji squares (≤16 wide).

    ``bg``: string for transparent cells. The default ideographic space keeps the
    background invisible inside a code block; ``"auto"`` picks ⬛ or ⬜ instead,
    for places that strip whitespace.
    """
    squares = to_squares(appearance)
    fill = pick_background(squares) if bg == "auto" else bg
    return "\n".join("".join(c if c is not None else fill for c in row) for row in squares)
