"""Coordinate-grid text rendering, for an LLM to design ``paint`` edits on.

Example (abridged)::

        0 1 2 3 4 ...31
     0  . . . . . ...
     7  . . . . . O A ...
    legend:
    O #5c2d28
    A #e8622c

Each cell is one palette symbol (``.`` = transparent); x runs left to right,
y top to bottom, matching ``"x,y"`` keys of the appearance ``paint`` dict.
Symbols are assigned in row-major order of first appearance, so the output
is deterministic for a given appearance.
"""

from __future__ import annotations

from typing import Dict, List

from .. import sprites

SYMBOLS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789@#$%&*+=?!"


def render(appearance: dict) -> str:
    """The composed 32x32 sprite as a symbol grid plus a colour legend."""
    grid = sprites.compose(appearance)
    symbols: Dict[str, str] = {}
    lines: List[str] = ["  " + "".join(f"{x:>2}" for x in range(len(grid[0])))]
    for y, row in enumerate(grid):
        cells = []
        for color in row:
            if color is None:
                cells.append(".")
                continue
            if color not in symbols:
                # more colours than symbols is practically impossible; reuse '~'
                symbols[color] = SYMBOLS[len(symbols)] if len(symbols) < len(SYMBOLS) else "~"
            cells.append(symbols[color])
        lines.append(f"{y:>2}" + "".join(f"{c:>2}" for c in cells))
    lines.append("legend (symbol colour; '.' = transparent):")
    lines.extend(f"{sym} {color}" for color, sym in symbols.items())
    return "\n".join(lines)
