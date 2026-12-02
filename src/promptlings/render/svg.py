"""Standalone SVG trading card for a creature.

Pixel art is emitted as ``shape-rendering="crispEdges"`` rects with
horizontal runs of equal colour merged, which keeps a card around 10-20 KB.
"""

from __future__ import annotations

import hashlib
import json
from typing import List, Optional, Tuple
from xml.sax.saxutils import escape

from .. import content, elements, sprites
from ..sprites import Grid
from . import element_color, rarity

CARD_W, CARD_H = 260, 380


def pixel_rects(grid: Grid, x: float = 0, y: float = 0, scale: float = 1) -> str:
    """SVG ``<rect>`` elements for a colour grid, merging horizontal runs."""
    out: List[str] = []
    for j, row in enumerate(grid):
        i = 0
        while i < len(row):
            col = row[i]
            if col is None:
                i += 1
                continue
            k = i
            while k + 1 < len(row) and row[k + 1] == col:
                k += 1
            out.append(
                f'<rect x="{x + i * scale:g}" y="{y + j * scale:g}" width="{(k - i + 1) * scale:g}" '
                f'height="{scale:g}" fill="{col}"/>'
            )
            i = k + 1
    return "".join(out)


def sprite_svg(appearance: dict, scale: int = 8) -> str:
    """Just the creature, as a small standalone SVG."""
    grid = sprites.compose(appearance)
    n = len(grid)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{n * scale}" height="{n * scale}" '
        f'viewBox="0 0 {n} {n}" shape-rendering="crispEdges">{pixel_rects(grid)}</svg>'
    )


def _record(rec: object) -> str:
    if isinstance(rec, dict):
        w = rec.get("wins", rec.get("w", 0))
        l_ = rec.get("losses", rec.get("l", 0))
        return f"{w}W · {l_}L"
    if isinstance(rec, (list, tuple)) and len(rec) >= 2:
        return f"{rec[0]}W · {rec[1]}L"
    return str(rec) if rec not in (None, "") else "0W · 0L"


def _skills(skills: object) -> List[Tuple[str, str]]:
    """Normalize skills to (name, element) pairs."""
    out: List[Tuple[str, str]] = []
    if not isinstance(skills, (list, tuple)):
        return out
    known = content.all_skills()
    for s in skills:
        if isinstance(s, dict):
            out.append((str(s.get("name", s.get("id", "?"))), str(s.get("element", "neutral"))))
        elif isinstance(s, str) and s in known:
            out.append((known[s].name, known[s].element))
        else:
            out.append((str(s), "neutral"))
    return out


def wrap_description(text: object, width: int = 38, max_lines: int = 3) -> List[str]:
    """Word-wrap a user description to at most ``max_lines`` lines."""
    words = " ".join(str(text or "")[:280].split()).split(" ")
    lines: List[str] = []
    line = ""
    for word in words:
        while len(word) > width:  # hard-break very long words
            if line:
                lines.append(line)
                line = ""
            lines.append(word[:width])
            word = word[width:]
        candidate = f"{line} {word}".strip()
        if len(candidate) > width and line:
            lines.append(line)
            line = word
        else:
            line = candidate
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: width - 1].rstrip() + "…"
    return lines


def _truncate(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


def card(appearance: dict, info: Optional[dict] = None) -> str:
    """A standalone SVG trading card.

    ``info`` keys (all optional): ``name``, ``species`` (display name),
    ``level``, ``element``, ``record`` (str, ``{"wins","losses"}`` or a
    pair), ``skills`` (names, skill ids or dicts with name/element).
    """
    info = dict(info or {})
    sid = str(appearance.get("species", ""))
    sp = content.SPECIES.get(sid)
    name = str(info.get("name") or (sp.name if sp else "Promptling"))
    species_name = str(info.get("species") or info.get("species_name") or (sp.name if sp else sid))
    element = str(info.get("element") or (sp.element if sp else "neutral"))
    level = info.get("level", 1)
    tier, frame = rarity(level)  # type: ignore[arg-type]
    el_col = element_color(element)
    emoji = elements.ELEMENT_EMOJI.get(element, "⭐")
    skills = _skills(info.get("skills"))[:4]

    grid = sprites.compose(appearance)
    art_x, art_y, scale = 34, 64, 6  # 32*6 = 192 px art window
    # unique ids so several cards can be inlined into one HTML page
    uid = hashlib.sha1(json.dumps([appearance, info], sort_keys=True, default=str).encode()).hexdigest()[:8]

    desc = wrap_description(appearance.get("description") or info.get("description"))
    W, H = CARD_W, CARD_H + (14 * len(desc) + 10 if desc else 0)
    parts: List[str] = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'font-family="ui-monospace, SFMono-Regular, Menlo, Consolas, monospace">',
        f"<title>{escape(name)} - {escape(species_name)} Lv {escape(str(level))}</title>",
        "<defs>",
        f'<linearGradient id="frame-{uid}" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="{sprites.lighten(frame, 0.35)}"/>'
        f'<stop offset="0.5" stop-color="{frame}"/><stop offset="1" stop-color="{sprites.shade(frame, 0.3)}"/></linearGradient>',
        f'<linearGradient id="art-{uid}" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{sprites.lighten(el_col, 0.82)}"/>'
        f'<stop offset="1" stop-color="{sprites.lighten(el_col, 0.55)}"/></linearGradient>',
        "</defs>",
        f'<rect x="1" y="1" width="{W - 2}" height="{H - 2}" rx="16" fill="url(#frame-{uid})" stroke="#1c1a28" stroke-width="2"/>',
        f'<rect x="10" y="10" width="{W - 20}" height="{H - 20}" rx="10" fill="#fbf8f1"/>',
        # header
        f'<text x="20" y="34" font-size="17" font-weight="700" fill="#1c1a28">{escape(_truncate(name, 16))}</text>',
        f'<text x="{W - 20}" y="34" font-size="13" font-weight="700" text-anchor="end" fill="#1c1a28">Lv {escape(str(level))}</text>',
        f'<text x="20" y="52" font-size="11" fill="#5a566b">{escape(_truncate(species_name, 18))}</text>',
        f'<rect x="{W - 94}" y="41" width="74" height="15" rx="7.5" fill="{el_col}"/>',
        f'<text x="{W - 57}" y="52" font-size="10" font-weight="700" text-anchor="middle" fill="#1c1a28">'
        f"{escape(emoji)} {escape(element.upper())}</text>",
        # art window
        f'<rect x="{art_x - 4}" y="{art_y - 4}" width="{32 * scale + 8}" height="{32 * scale + 8}" rx="6" '
        f'fill="url(#art-{uid})" stroke="{sprites.shade(el_col, 0.35)}" stroke-width="2"/>',
        f'<g shape-rendering="crispEdges">{pixel_rects(grid, art_x, art_y, scale)}</g>',
        # stats strip
        f'<text x="20" y="282" font-size="11" fill="#1c1a28"><tspan font-weight="700">Record</tspan> {escape(_record(info.get("record")))}</text>',
        f'<text x="{W - 20}" y="282" font-size="11" text-anchor="end" font-weight="700" fill="{sprites.shade(frame, 0.25)}">'
        f"★ {escape(tier)}</text>",
        f'<line x1="20" y1="290" x2="{W - 20}" y2="290" stroke="#d9d3c4" stroke-width="1"/>',
    ]
    if not skills:
        parts.append('<text x="20" y="308" font-size="11" fill="#8a8597">No skills yet - keep prompting!</text>')
    for i, (sname, sel) in enumerate(skills):
        cx = 20 + (i % 2) * 112
        cy = 306 + (i // 2) * 20
        parts.append(f'<circle cx="{cx + 5}" cy="{cy - 4}" r="4.5" fill="{element_color(sel)}" stroke="#1c1a28" stroke-width="1"/>')
        parts.append(f'<text x="{cx + 14}" y="{cy}" font-size="10.5" fill="#1c1a28">{escape(_truncate(sname, 14))}</text>')
    for i, line in enumerate(desc):
        parts.append(f'<text x="20" y="{CARD_H - 30 + i * 14}" font-size="10" font-style="italic" '
                     f'fill="#5a566b">{escape(line)}</text>')
    parts.append(
        f'<text x="{W / 2:g}" y="{H - 18}" font-size="9" text-anchor="middle" fill="#8a8597">PROMPTLINGS</text>'
    )
    parts.append("</svg>")
    return "".join(parts)

