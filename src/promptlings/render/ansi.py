"""Truecolor half-block terminal rendering.

Each text row shows two pixel rows: ``▀`` takes the upper pixel as the
foreground colour and the lower pixel as the background.  Transparent pixels
use the terminal's default background, so the art sits on any theme.
"""

from __future__ import annotations

from typing import Optional

from .. import sprites
from ..sprites import Grid
from . import crop

RESET = "\x1b[0m"


def _fg(color: str) -> str:
    r, g, b = sprites.parse_hex(color)
    return f"\x1b[38;2;{r};{g};{b}m"


def _bg(color: str) -> str:
    r, g, b = sprites.parse_hex(color)
    return f"\x1b[48;2;{r};{g};{b}m"


def _cell(top: Optional[str], bottom: Optional[str]) -> str:
    if top is None and bottom is None:
        return RESET + " "
    if top is None:
        return RESET + _fg(bottom) + "▄"  # type: ignore[arg-type]
    if bottom is None:
        return RESET + _fg(top) + "▀"
    if top == bottom:
        return _fg(top) + _bg(top) + "█"
    return _fg(top) + _bg(bottom) + "▀"


def render_grid(grid: Grid, indent: int = 0) -> str:
    """Render any colour grid (cropped by the caller) as half-block lines."""
    rows = [list(r) for r in grid]
    if len(rows) % 2:
        rows.append([None] * len(rows[0]))
    lines = []
    for y in range(0, len(rows), 2):
        pairs = list(zip(rows[y], rows[y + 1]))
        while pairs and pairs[-1] == (None, None):
            pairs.pop()
        out, prev = [" " * indent], ""
        for top, bottom in pairs:
            cell = _cell(top, bottom)
            prefix, glyph = cell[:-1], cell[-1]
            out.append(glyph if prefix == prev else cell)
            prev = prefix
        lines.append("".join(out) + RESET)
    return "\n".join(lines)


def render(appearance: dict, indent: int = 0) -> str:
    """Creature as truecolor half-blocks with empty margins cropped."""
    return render_grid(crop(sprites.compose(appearance), even_height=True), indent=indent)
