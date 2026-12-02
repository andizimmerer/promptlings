"""Renderers for Promptlings creatures and battles.

* :mod:`.ansi`   - truecolor half-block art for real terminals
* :mod:`.emoji`  - coloured-square emoji art for agent chat output
* :mod:`.svg`    - standalone SVG trading card
* :mod:`.replay` - self-contained animated HTML battle replay
* :mod:`.gif`    - optional GIF export (needs Pillow)

Shared helpers (element colours, rarity tiers, cropping) live here.
"""

from __future__ import annotations

from typing import List, Optional, Tuple

from ..sprites import Grid, bbox

ELEMENT_COLORS = {
    "ember": "#ff7a2f",
    "tide": "#3d9be9",
    "bloom": "#4cbb5a",
    "stone": "#a08f74",
    "volt": "#f5c518",
    "gale": "#8fd8cf",
    "glitch": "#d63fa8",
    "neutral": "#b4b4c0",
}

# (min level, name, frame colour)
RARITY_TIERS: Tuple[Tuple[int, str, str], ...] = (
    (40, "Legendary", "#f5b82e"),
    (30, "Epic", "#a66cff"),
    (20, "Rare", "#3d8bfd"),
    (10, "Uncommon", "#3fbf6f"),
    (0, "Common", "#9aa3b5"),
)


def element_color(element: Optional[str]) -> str:
    return ELEMENT_COLORS.get(str(element or "neutral"), ELEMENT_COLORS["neutral"])


def rarity(level: int) -> Tuple[str, str]:
    """(tier name, frame colour) for a creature level."""
    try:
        lvl = int(level)
    except (TypeError, ValueError):
        lvl = 1
    for floor, name, color in RARITY_TIERS:
        if lvl >= floor:
            return name, color
    return RARITY_TIERS[-1][1], RARITY_TIERS[-1][2]


def crop(grid: Grid, pad: int = 0, even_height: bool = False) -> Grid:
    """Trim fully transparent margins (keeping ``pad`` pixels around)."""
    box = bbox(grid)
    if box is None:
        return [[None]]
    x0, y0, x1, y1 = box
    h, w = len(grid), len(grid[0])
    x0, y0 = max(0, x0 - pad), max(0, y0 - pad)
    x1, y1 = min(w - 1, x1 + pad), min(h - 1, y1 + pad)
    out: List[List[Optional[str]]] = [list(row[x0:x1 + 1]) for row in grid[y0:y1 + 1]]
    if even_height and len(out) % 2:
        out.append([None] * len(out[0]))
    return out


__all__ = ["ELEMENT_COLORS", "RARITY_TIERS", "element_color", "rarity", "crop"]
