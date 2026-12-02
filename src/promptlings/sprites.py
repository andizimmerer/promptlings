"""Pixel-art sprites for Promptlings.

Every creature is composed on a 32x32 canvas from readable string grids:

* a **base sprite** per species, drawn with *role letters* that are resolved
  against the creature's palette (so recolouring is free);
* **eye stamps** (round / sleepy / sparkle / fierce) placed at per-species
  eye anchors;
* **overlays** for every mutation, accessory and badge, placed through
  per-species anchors (head top, eyes, neck, back, tail, wings).

Layer order: back effects (wings, mane) -> body -> body mutations ->
accessories -> user ``paint`` -> badges -> aura.  ``compose()`` returns a 32x32 grid of
``"#rrggbb"`` strings (``None`` = transparent).

Role letters used in base sprites::

    .  transparent        O  outline (dark primary)   D  nose/mouth (darker)
    P  primary            p  primary shade            L  primary highlight
    S  secondary          s  secondary shade          T  secondary highlight
    A  accent             a  accent shade             H  blush
    E  eyes               W  white

Overlay art additionally uses fixed colours (see ``FIXED``).  ``'.'`` in an
overlay means "leave the pixel underneath alone".
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from . import content

SIZE = 32
Grid = List[List[Optional[str]]]
Point = Tuple[int, int]
RGB = Tuple[int, int, int]

# --------------------------------------------------------------------------
# palette helpers
# --------------------------------------------------------------------------

_INK = (26, 20, 38)  # deep violet-black used for outlines and shading


def parse_hex(value: str) -> RGB:
    """Parse ``#rgb`` / ``#rrggbb`` (or a ``content.NAMED_COLORS`` name)."""
    v = (value or "").strip().lower()
    if v in content.NAMED_COLORS:
        v = content.NAMED_COLORS[v]
    v = v.lstrip("#")
    if len(v) == 3:
        v = "".join(ch * 2 for ch in v)
    if len(v) != 6:
        raise ValueError(f"bad colour: {value!r}")
    try:
        return (int(v[0:2], 16), int(v[2:4], 16), int(v[4:6], 16))
    except ValueError:
        raise ValueError(f"bad colour: {value!r}") from None


def to_hex(rgb: Sequence[float]) -> str:
    r, g, b = (max(0, min(255, int(round(c)))) for c in rgb[:3])
    return f"#{r:02x}{g:02x}{b:02x}"


def mix(a: str, b: str, t: float) -> str:
    """Linear blend from colour ``a`` (t=0) to colour ``b`` (t=1)."""
    ra, rb = parse_hex(a), parse_hex(b)
    return to_hex(tuple(x + (y - x) * t for x, y in zip(ra, rb)))


def shade(color: str, amount: float = 0.25) -> str:
    """Darken toward a deep violet ink (nicer than pure black)."""
    return mix(color, to_hex(_INK), amount)


def lighten(color: str, amount: float = 0.25) -> str:
    return mix(color, "#ffffff", amount)


def luminance(color: str) -> float:
    r, g, b = parse_hex(color)
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0


# Fixed colours for overlays (never palette dependent).
FIXED: Dict[str, str] = {
    "K": "#1c1a28",  # ink
    "k": "#34324a",  # charcoal (hats)
    "g": "#686c84",  # dark grey
    "G": "#a4aabf",  # grey
    "w": "#dfe6f0",  # off-white
    "W": "#ffffff",
    "R": "#e8434f",  # red
    "r": "#a8263a",  # dark red
    "Y": "#ffd84a",  # gold / yellow
    "y": "#d99a1e",  # dark gold
    "Z": "#fff6b0",  # pale yellow (flame core, sparks)
    "F": "#ff8a1f",  # fire orange
    "f": "#e2471d",  # fire red
    "C": "#a6f4ff",  # crystal / bubble cyan
    "c": "#3fb4e0",  # deep cyan
    "B": "#4d8cff",  # blue
    "b": "#2c55b8",  # dark blue
    "V": "#68cc58",  # leaf green
    "v": "#2f8a3a",  # dark leaf
    "N": "#9a6738",  # bark
    "n": "#5e3b1c",  # dark bark
    "U": "#9466e0",  # purple
    "u": "#5b3aa0",  # dark purple
    "X": "#ff9fc8",  # pink
    "x": "#e0559a",  # dark pink
    "M": "#ff3fd0",  # glitch magenta
    "Q": "#2ef2ff",  # glitch cyan
    "J": "#7dff8a",  # glitch lime
    "I": "#f6f1ff",  # pearl
    "j": "#cfd8ea",  # cloud shade
}


def role_colors(palette: Dict[str, str]) -> Dict[str, str]:
    """Resolve role letters against an appearance palette."""
    prim = to_hex(parse_hex(palette.get("primary", "#e8622c")))
    sec = to_hex(parse_hex(palette.get("secondary", "#ffd9a8")))
    acc = to_hex(parse_hex(palette.get("accent", "#ffcc33")))
    eye = to_hex(parse_hex(palette.get("eyes", "#222222")))
    return {
        "P": prim, "p": shade(prim, 0.22), "L": lighten(prim, 0.38),
        "O": shade(prim, 0.68), "D": shade(prim, 0.8),
        "S": sec, "s": shade(sec, 0.2), "T": lighten(sec, 0.45),
        "A": acc, "a": shade(acc, 0.25),
        "E": eye, "H": mix(prim, "#ff5d8f", 0.55),
    }


def palette_map(palette: Dict[str, str]) -> Dict[str, str]:
    out = dict(FIXED)
    out.update(role_colors(palette))
    return out


# --------------------------------------------------------------------------
# art primitives
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Art:
    """A small overlay grid with an anchor pixel (ax, ay)."""

    rows: Tuple[str, ...]
    ax: int
    ay: int
    outline: bool = True  # auto-outline into empty canvas cells

    @property
    def w(self) -> int:
        return max(len(r) for r in self.rows)

    @property
    def h(self) -> int:
        return len(self.rows)

    def mirrored(self) -> "Art":
        w = self.w
        return Art(tuple(r.ljust(w, ".")[::-1] for r in self.rows), w - 1 - self.ax, self.ay, self.outline)


def art(block: str, ax: Optional[int] = None, ay: Optional[int] = None, outline: bool = True) -> Art:
    """Build an :class:`Art` from a whitespace-indented multi-line block.

    The anchor defaults to the bottom row, left-of-centre column (so an
    even-width hat centres on a ``head_top`` anchor given as the left of the
    two centre columns).
    """
    rows = tuple(line.strip() for line in block.strip("\n").splitlines() if line.strip())
    w = max(len(r) for r in rows)
    rows = tuple(r.ljust(w, ".") for r in rows)
    return Art(rows, (w - 1) // 2 if ax is None else ax, len(rows) - 1 if ay is None else ay, outline)


class Canvas:
    """A 32x32 colour grid with stamping helpers."""

    def __init__(self, colors: Dict[str, str]):
        self.colors = colors
        self.px: Grid = [[None] * SIZE for _ in range(SIZE)]

    def get(self, x: int, y: int) -> Optional[str]:
        if 0 <= x < SIZE and 0 <= y < SIZE:
            return self.px[y][x]
        return None

    def put(self, x: int, y: int, color: Optional[str], under: bool = False) -> None:
        if color is None or not (0 <= x < SIZE and 0 <= y < SIZE):
            return
        if under and self.px[y][x] is not None:
            return
        self.px[y][x] = color

    def stamp(self, a: Art, x: int, y: int, under: bool = False) -> None:
        """Draw art so that its anchor lands on (x, y)."""
        ox, oy = x - a.ax, y - a.ay
        mine: Dict[Point, str] = {}
        for j, row in enumerate(a.rows):
            for i, ch in enumerate(row):
                if ch != ".":
                    mine[(ox + i, oy + j)] = self.colors[ch]
        if a.outline:
            ring: Dict[Point, str] = {}
            for (px, py), col in mine.items():
                for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                    q = (px + dx, py + dy)
                    if q not in mine and self.get(*q) is None and q not in ring:
                        ring[q] = shade(col, 0.62)
            for (px, py), col in ring.items():
                self.put(px, py, col)
        for (px, py), col in mine.items():
            self.put(px, py, col, under=under)

    def mask(self) -> Set[Point]:
        return {(x, y) for y in range(SIZE) for x in range(SIZE) if self.px[y][x] is not None}


# --------------------------------------------------------------------------
# species base sprites
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class SpeciesArt:
    grid: Tuple[str, ...]
    eyes: Tuple[Point, Point]  # top-left of each 2x3 eye box (left, right)
    head_top: Point  # top outline of the head, left-of-centre column
    head_box: Tuple[int, int, int, int]  # x0, y0, x1, y1 (inclusive) of the head
    horns: Tuple[Point, Point]  # horn base points (left, right)
    neck: Tuple[int, int, int]  # x0, x1, y of the neck band
    cheek: Point  # bandage spot
    back: Tuple[int, int]  # columns spanned by the back contour (spikes, fins)
    torso: Tuple[int, int, int, int]  # cx, cy, rx, ry of the back/torso patch
    tail: Point  # tail tip
    wings: Tuple[int, int, int]  # left root x, right root x, shoulder y
    facing: int = 0  # 0 = front, 1 = facing right


EMBERKIT_ART = SpeciesArt(
    grid=(
        "................................",
        "................................",
        "................................",
        "................................",
        "......O................O........",
        ".....OPO..............OPO.......",
        ".....OPPO............OPPO.......",
        ".....OPSPO..OOOOOO..OPSPO.......",
        ".....OPSSPOOPPPPPPOOPSSPO.......",
        ".....OPSSPPPPPPPPPPPPSSPO.......",
        "....OPPSPPPPPPPPPPPPPPSPPO......",
        "...OPLLPPPPPPPPPPPPPPPPPPpO.....",
        "...OPLPPPPPPPPPPPPPPPPPPPpO.....",
        "..OPPPPPPPPPPPPPPPPPPPPPPPpO....",
        "..OPPPPPPPPPPPPPPPPPPPPPPPpO.OO.",
        "..OPPPPPPPPPPPPPPPPPPPPPPPpOOAAO",
        "..OPPPSSSSSSSSSSSSSSSSSSPPpOAZAO",
        "...OSSHHSSSSSDDSSSSSHHSSSpOOAZAO",
        "...OSSSSSSSSDSSDSSSSSSSSsO.OAAO.",
        "....OSSSSSSSSDDSSSSSSSSsO.OaAaO.",
        ".....OOSSSSSSSSSSSSSSsOO..OSSSO.",
        ".......OOOSSSSSSSSSSOOO..OSSSPO.",
        ".......OPPOOOOOOOOOOPPO..OPPPPO.",
        "......OPPPSSSSSSSSSSPPpO.OPPPpO.",
        "......OPPSSSSSSSSSSSSPpOOPPPpO..",
        "......OPPSSSSSSSSSSSSPpOPPPPpO..",
        "......OPPSSSSSSSSSSSSPpPPPPpO...",
        "......OPPOSSOSSSSOSSOPpPPppO....",
        "......OPOSSSSOSSOSSSSOpppOO.....",
        ".......OOOOOOO..OOOOOOOOO.......",
        "................................",
        "................................",
    ),
    eyes=((8, 13), (20, 13)),
    head_top=(14, 7),
    head_box=(2, 7, 27, 21),
    horns=((10, 8), (19, 8)),
    neck=(8, 21, 22),
    cheek=(7, 10),
    back=(7, 22),
    torso=(15, 25, 7, 4),
    tail=(29, 16),
    wings=(7, 22, 19),
)


PEBBLOP_ART = SpeciesArt(
    grid=(
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "..........OOOOOOOO..............",
        "........OOLLLLPPPPOO............",
        ".......OLLPPPPPPPPPPO...........",
        "......OLppppppppppppOO..........",
        ".....OLPPPPPPAPPPPPPPO..OO......",
        ".....OPPPPPPPPPPPPPOOSO.OSO.....",
        "....OppppppppppppppOSSOOSSO.....",
        "....OPPPAPPPPPPPPPPOSSSSSSSOO...",
        "...OPPPPPPPPPPPPPPOSSSSSSSSSSO..",
        "...OppppppppppppppOSSSSSSSSSSO..",
        "...OPPPPPPPPPPAPPOSSSSSSSSSSSSO.",
        "...OPPPPPPPPPPPPPOSSSSSSSSSSSSO.",
        "...OppppppppppppOSSSSSSSSSSSSSSO",
        "...OPPPAPPPPPPPPOSSHHSSSSSSSDDSO",
        "....OPPPPPPPPPPPPOSSSSSSSSSSSSO.",
        "....OpppppppppppppOSSSSSDDSSSO..",
        "..OOOPPPPPPPAPPPPPPOSSSSSSSSO...",
        ".OppOOPPPPPPPPPPPPPPOOOOOOOO....",
        "OppppOOppppppppppppppO..........",
        ".OOOO..OOOOOOOOOOOOOOO..........",
        ".......OppppO..OppppO...........",
        ".......OppppO..OppppO...........",
        "........OOOO....OOOO............",
        "................................",
    ),
    eyes=((20, 16), (26, 16)),
    head_top=(23, 13),
    head_box=(17, 12, 31, 25),
    horns=((19, 13), (27, 13)),
    neck=(17, 21, 24),
    cheek=(9, 13),
    back=(4, 18),
    torso=(11, 17, 7, 6),
    tail=(1, 26),
    wings=(10, 15, 14),
    facing=1,
)


DRIZZLET_ART = SpeciesArt(
    grid=(
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "........OOOO..OOOOOOOOOO..OOOO..",
        ".......OSSSSOOPPPPPPPPPPOOSSSSO.",
        "......OSsssSOPLLPPPPPPPPPOSsssSO",
        ".......OSSSOPLPPPPPPPPPPPPOSSSO.",
        ".......OOOOPPPPPPPPPPPPPPPPOOOO.",
        "......OSSOPPPPPPPPPPPPPPPPPPOSSO",
        ".....OSsssOPPPPPPPPPPPPPPPPPOsss",
        "......OSSOPPPPPPPPPPPPPPPPPPOSSO",
        ".......OOOPPPPPPPPPPPPPPPPPPOOO.",
        ".......OSOPPHHPPPPPPPPPPHHPPOSO.",
        "......OSssOPPPPDPPPPPPDPPPPOssSO",
        "....OOOOSSSOPPPPDDDDDDPPPPOSSSO.",
        "..OOPPPPOOOPOOPPPPPPPPPPOO.OOO..",
        ".OPLPPPPPOPPPPOOOOOOOOOOO.......",
        "OPPPPPPPPOPPPPPPPPPPPPPpO.......",
        "OPPPPPPPPOPPPPPPPPPPPPPpO.......",
        ".OPPPPPPPOPPPAAAAAAAAPpO........",
        "..OOPPPPpOPAAAAAAAAAAAPO........",
        "....OOOOOOPPOAAAAAAAOPPO........",
        "........OPPPPOOOOOOOPPPPO.......",
        "........OPPPPO.....OPPPPO.......",
        ".........OOOO.......OOOO........",
        "................................",
        "................................",
    ),
    eyes=((14, 13), (22, 13)),
    head_top=(18, 8),
    head_box=(10, 8, 28, 20),
    horns=((13, 9), (24, 9)),
    neck=(12, 22, 21),
    cheek=(14, 10),
    back=(10, 23),
    torso=(14, 23, 6, 3),
    tail=(3, 22),
    wings=(14, 23, 14),
    facing=1,
)


MOSSNAP_ART = SpeciesArt(
    grid=(
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "........OOOOOOOO................",
        "......OOPPLLPAPPOO..............",
        ".....OPPLPPPAaAPPPO...OOOOO.....",
        "....OPPAaAPPPPPPPPPO.OPPPPPOO...",
        "...OPPPAPPPPPPPPPPPPOPLPPPPPPO..",
        "..OSPPPPPPPPPPPPPPPPOLPPPPPPPPO.",
        "..OSSPPPPPPPPPPPPPPSOPPPPPPPPPO.",
        ".OSSSSSPPPPPPPPPSSSSOPPPPPPPPPO.",
        ".OSssSSSSSSSSSSSSSsSOPPPPPPPPPO.",
        ".OSSSsSSSSsSSSSsSSSSOPPHPPPDPO..",
        ".OSSSSsSSSSsSSsSSSSSOPPPPDDPO...",
        ".OSSSSSsSSSSsSSSSSSSOOPPPPPO....",
        ".OSSSSSSsSSSSsSSSSSSOOOOOOO.....",
        "OOOOOOOOOOOOOOOOOOOOOO..........",
        "OssssssssssssssssssssO..........",
        ".OOOOOOOOOOOOOOOOOOOO...........",
        "...OPPPPO......OPPPPO...........",
        "...OPPPPO......OPPPPO...........",
        "...OPpPPO......OPpPPO...........",
        "....OOOO........OOOO............",
        "................................",
        "................................",
    ),
    eyes=((22, 15), (26, 15)),
    head_top=(25, 12),
    head_box=(20, 12, 31, 22),
    horns=((22, 13), (28, 13)),
    neck=(20, 24, 22),
    cheek=(9, 18),
    back=(3, 19),
    torso=(11, 15, 8, 4),
    tail=(1, 22),
    wings=(9, 14, 14),
    facing=1,
)


SPARKOWL_ART = SpeciesArt(
    grid=(
        "................................",
        "................................",
        "................................",
        "................................",
        "......O................O........",
        ".....OSO..............OSO.......",
        ".....OASO............OSAO.......",
        ".....OSSSO..........OSSSO.......",
        ".....OSSSSOOOOOOOOOOSSSSO.......",
        ".....OSSSOOPPPPPPPPOOSSSO.......",
        ".....OSSOPPPPPPPPPPPPOSSO.......",
        ".....OSOPPPPPPPPPPPPPPOSO.......",
        ".....OOPPLLLLPPPPLLLLPPOO.......",
        ".....OPPLLLLLLPPLLLLLLPPO.......",
        "....OOPLLLLLLLLLLLLLLLLPOO......",
        "...OSOPLLLLLLLLLLLLLLLLPOSO.....",
        "...OSOPLLLLLLLLLLLLLLLLPOSO.....",
        "..OSSOPPLLLLLLLLLLLLLLPPOSSO....",
        "..OSSOPPPLLLLLOOLLLLLPPPOSSO....",
        "..OSSSOPPPLLLLOOLLLLPPPOSSSO....",
        "..OSSSOPPPPPPPPPPPPPPPPOSSSO....",
        "..OSSSSOPPPPSSSSSSPPPPOSSSSO....",
        "..OSSSSOPPPSSSAASSSPPPOSSSSO....",
        "..OSSSSOPPSSSSSAASSSPPOSSSSO....",
        "...OSSSOPPSSSSAASSSSPPOSSSO.....",
        "...OSSSOPPPSSSSAASSSPPOSSSO.....",
        "....OOOOPPPPSSSSSSPPPPOOOO......",
        ".......OOPPPPPPPPPPPPOO.........",
        ".........OaaOOOOOOaaO...........",
        ".........OaOaO..OaOaO...........",
        "..........O.O....O.O............",
        "................................",
    ),
    eyes=((10, 15), (18, 15)),
    head_top=(14, 8),
    head_box=(4, 8, 25, 19),
    horns=((8, 9), (21, 9)),
    neck=(8, 21, 20),
    cheek=(8, 11),
    back=(6, 23),
    torso=(15, 23, 6, 4),
    tail=(25, 26),
    wings=(5, 24, 22),
)


GUSTAIL_ART = SpeciesArt(
    grid=(
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "................................",
        "...........OOO........OOO.......",
        "..........OPHPO......OPHPO......",
        "..........OPPPOOOOOOOOPPPO......",
        "..........OOPPPPPPPPPPPPOO......",
        ".........OPLLPPPPPPPPPPPPPO.....",
        ".........OPLPPPPPPPPPPPPPPO.....",
        "........OppppppPPPPPPppppppO....",
        "........OppppppPPPPPPppppppO....",
        "........OppppppPPPPPPppppppO....",
        ".........OPPPPPSSSSSSPPPPPO.....",
        "..........OPPSSSSDDSSSSPPO......",
        "...........OOSSSSSSSSSSOO.......",
        "............OPOOSSSSOOPO........",
        "...........OPPPOOOOOOPPPO.......",
        "...........OPPLLLLLLLPPPO.......",
        "....OOO....OPPLLLLLLLPPPO.......",
        "...OSSSOO..OPPLLLLLLLPPO........",
        "..OSSSSSSOOOPPLLLLLLLPPO.OOOO...",
        ".OSSSSSOOOOOOPOOLLLLOOPOOSSSSO..",
        ".OSSSSOSSSSSSOSSOOOOSSOSSSSSSSO.",
        "OSSSSSSSSSSSSSSSSSSSSSSSSSSSSSSO",
        "OSSTTSSSSSSSSSSSSSSSSSSSSSSTTSSO",
        "OSSSSSSAASSSSSSSSSSAASSSSSSSSSSO",
        ".OsssSSSSssssSSSSssssSSSSssssSO.",
        "..OOOsssOOOOsssOOOOsssOOOOsssO..",
        ".....OOO....OOO....OOO....OOO...",
    ),
    eyes=((12, 12), (20, 12)),
    head_top=(17, 8),
    head_box=(8, 6, 27, 17),
    horns=((12, 9), (23, 9)),
    neck=(12, 23, 18),
    cheek=(11, 11),
    back=(11, 24),
    torso=(17, 21, 5, 3),
    tail=(4, 23),
    wings=(11, 24, 20),
)


SPECIES_ART: Dict[str, SpeciesArt] = {
    "emberkit": EMBERKIT_ART,
    "pebblop": PEBBLOP_ART,
    "drizzlet": DRIZZLET_ART,
    "mossnap": MOSSNAP_ART,
    "sparkowl": SPARKOWL_ART,
    "gustail": GUSTAIL_ART,
}


# --------------------------------------------------------------------------
# eyes
# --------------------------------------------------------------------------

# Left eye; the right eye is mirrored for asymmetric styles.  2 wide, 3 tall.
EYE_ART: Dict[str, Tuple[str, ...]] = {
    "round": ("WE", "EE", "EE"),
    "sleepy": ("..", "DD", "EE"),
    "sparkle": ("WE", "EW", "EE"),
    "fierce": ("E.", "ED", "EE"),
}
# Extra pixels drawn above the eye box (row -1), per style.
EYE_BROWS: Dict[str, str] = {"fierce": "D."}
_EYE_MIRROR = {"fierce"}


# --------------------------------------------------------------------------
# overlay art
# --------------------------------------------------------------------------

# Horns: left horn, anchored at its base; the right horn is mirrored.
ROCK_HORN = art("""
    g...
    Gg..
    wGg.
    .wGg
    ..GG
""", ax=2, ay=4)

LIGHTNING_HORN = art("""
    Z..
    YZ.
    .YY
    YY.
    .Yy
""", ax=1, ay=4)

# Wings: left wing, anchored at its root (bottom-right); right is mirrored.
FIRE_WING = art("""
    f...f.....
    Ff..Ff..f.
    FFf.FFf.Ff
    YFFfFFFfFf
    ZYFFFFFFFf
    .ZYYFFFFFf
    ..ZZYYFFFf
    ....ZZYYFF
    ......ZYYF
    ........YF
""", ax=9, ay=9)

STORM_WING = art("""
    ...jjjj...
    ..jwwwwj..
    .jwWWWwwj.
    jwWWWwwwwj
    jWWWwwYwwj
    .jwwwYYwwj
    ..jjwwYwwj
    ...jjjYwwj
    .....jjwwj
    .......jjj
""", ax=9, ay=9)

CLOUD_PUFF = art("""
    ....GG..GGG...
    ..GGwwGGwwwG..
    .GwwWWwwwWWwG.
    GwWWWwwwwwWwwG
    GwwwwwGwwwwwwG
    .GgggYggggYgg.
    ..ggYY.gggYY..
    ....Y.....Y...
""", ax=7, ay=4)


SPIKE_CLUSTER = art("""
    F...Z...F
    .Fg.g.gF.
    ..gkkkg..
    Zgk...kgZ
    ..gkkkg..
    .Fg.g.gF.
    F...Z...F
""", ax=4, ay=3)

TREE = art("""
    ...VVVV...
    ..VVZVVVV.
    .VVZVVRVVV
    .VVVVVVVvV
    .VRVVVVvVv
    ..vVVvVvv.
    ....nN....
    ....nN....
""", ax=4, ay=7)

LEAF = art("""
    VV.
    vVV
    .vv
""", ax=1, ay=0)

STONE_SPIKE = art("""
    .w.
    .Gg
    wGg
""", ax=1, ay=2)

THORN = art("""
    v..
    .vV
    .VV
""", ax=1, ay=2)

CRYSTAL_SHARD = art("""
    .C.
    CWc
    CCc
""", ax=1, ay=2)

HALO = art("""
    ..ZZZZZZ..
    .Y......Y.
    ..yyyyyy..
""", ax=4, ay=2, outline=False)

SEA_CROWN = art("""
    .I..I..I.
    .c.cCc.c.
    cCcCICcCc
    cccccccccc
""", ax=4, ay=3)

FLOWER_CROWN = art("""
    .X...Z...X.
    XYXV.Y.VXYX
    .XvVYZYVvX.
""", ax=5, ay=2)

SKY_CROWN = art("""
    .W...W...W.
    WC..WCW..CW
    CWWCWWWCWWC
""", ax=5, ay=2)

# Head accessories: (art, sink) where sink = rows pushed into the head.
TOPHAT = art("""
    ..kkkkkk..
    ..kgkkkk..
    ..kgkkkk..
    ..RRRRRR..
    kkkkkkkkkk
""", ax=4)

BEANIE = art("""
    .....WW.....
    ....BBBB....
    ..BBBBBBBB..
    .BBBBBBBBBB.
    bwbwbwbwbwbw
""", ax=5)

WIZARD_HAT = art("""
    ........uU..
    .......UU...
    ......UUU...
    .....UUYUU..
    .....UUUUU..
    ....UZUUUUU.
    ...UUUUUUYUU
    uuuuuuuuuuuuu
""", ax=6)

PARTY_HAT = art("""
    ..ZZ..
    ..YX..
    ..XY..
    .XYXX.
    .YXXY.
    XXYXXY
""", ax=2)

BOW = art("""
    .RR.RR.
    RRWrWRR
    RRRrRRR
    .RR.RR.
""", ax=3, ay=3)

BOWTIE = art("""
    RR...RR
    RRRrRRR
    RR...RR
""", ax=3, ay=1)

CHAMPION_CROWN = art("""
    Y..Y..Y
    YY.Y.YY
    YRYBYRY
    yyyyyyy
""", ax=3)

BANDAGE = art("""
    WW..
    WXW.
    .WXW
    ..WW
""", ax=1, ay=1)

HEAD_ACCESSORIES: Dict[str, Tuple[Art, int]] = {
    "tophat": (TOPHAT, 1),
    "beanie": (BEANIE, 2),
    "wizard_hat": (WIZARD_HAT, 1),
    "party_hat": (PARTY_HAT, 1),
}
CROWNS: Dict[str, Art] = {"sea_crown": SEA_CROWN, "flower_crown": FLOWER_CROWN, "sky_crown": SKY_CROWN}


# --------------------------------------------------------------------------
# composition
# --------------------------------------------------------------------------


@dataclass
class _Ctx:
    sp: SpeciesArt
    canvas: Canvas
    colors: Dict[str, str]
    body: Set[Point]
    accessories: Tuple[str, ...]
    seed: int
    eyes: Set[Point] = field(default_factory=set)

    def top(self, x: int) -> Optional[int]:
        """First body row in column x (the outline pixel), or None."""
        for y in range(SIZE):
            if (x, y) in self.body:
                return y
        return None

    def head_stack_top(self) -> int:
        """Topmost row used by the head accessory (or the head itself)."""
        hx, hy = self.sp.head_top
        for name in self.accessories:
            if name in HEAD_ACCESSORIES:
                a, sink = HEAD_ACCESSORIES[name]
                return hy + sink - a.ay
        return hy


def _resolve_palette(appearance: dict, species_id: str) -> Dict[str, str]:
    default = dict(content.SPECIES[species_id].palette) if species_id in content.SPECIES else {}
    given = appearance.get("palette") or {}
    out: Dict[str, str] = {}
    for key in ("primary", "secondary", "accent", "eyes"):
        val = given.get(key) if isinstance(given, dict) else None
        try:
            out[key] = to_hex(parse_hex(val)) if val else default.get(key, "#888888")
        except (ValueError, AttributeError, TypeError):
            out[key] = default.get(key, "#888888")
    return out


def _species_id(appearance: dict) -> str:
    sid = str(appearance.get("species", "")).lower()
    return sid if sid in SPECIES_ART else "emberkit"


def _list(appearance: dict, key: str) -> Tuple[str, ...]:
    val = appearance.get(key) or ()
    if isinstance(val, str):
        val = (val,)
    return tuple(str(v) for v in val)


# ---- mutations -----------------------------------------------------------


def _recolor_torso(c: _Ctx, pick: Callable[[int, int, str], Optional[str]]) -> None:
    cx, cy, rx, ry = c.sp.torso
    for y, row in enumerate(c.sp.grid):
        for x, ch in enumerate(row):
            if ch in "PpL" and ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1.0:
                col = pick(x, y, ch)
                if col:
                    c.canvas.put(x, y, c.colors[col])


def _contour(c: _Ctx, x0: int, x1: int, step: int) -> List[Point]:
    pts = []
    for x in range(x0, x1 + 1, step):
        y = c.top(x)
        if y is not None:
            pts.append((x, y))
    return pts


def _flame_mane(c: _Ctx) -> None:
    x0, y0, x1, y1 = c.sp.head_box
    head = {(x, y) for (x, y) in c.body if x0 <= x <= x1 and y0 <= y <= y1}
    ring1 = _dilate(head) - head
    ring2 = _dilate(head | ring1) - head - ring1
    for (x, y) in ring2:
        if y <= y1 - 2:
            c.canvas.put(x, y, c.colors["f"])
    for (x, y) in ring1:
        c.canvas.put(x, y, c.colors["F"])
    # flame tongues licking upward from the top of the mane
    heights = (2, 4, 3, 5, 2, 4, 3)
    for i, x in enumerate(range(x0 + 2, x1 - 1, 3)):
        ys = [y for (px, y) in ring2 | ring1 if px == x]
        if not ys:
            continue
        t, h = min(ys), heights[i % len(heights)]
        for k in range(h):
            c.canvas.put(x, t - k, c.colors["f" if k == h - 1 else "F"])
            if k < h - 2:
                c.canvas.put(x + 1, t - k, c.colors["f"])
            if 0 < k < h - 1:
                c.canvas.put(x - 1 + (i % 2) * 2, t - k + 1, c.colors["Y"])


def _dilate(pts: Set[Point]) -> Set[Point]:
    out = set(pts)
    for (x, y) in pts:
        for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)):
            q = (x + dx, y + dy)
            if 0 <= q[0] < SIZE and 0 <= q[1] < SIZE:
                out.add(q)
    return out


def _wings(c: _Ctx, wing: Art) -> None:
    lx, rx, y = c.sp.wings
    c.canvas.stamp(wing, lx, y)
    c.canvas.stamp(wing.mirrored(), rx, y)


def _horns(c: _Ctx, horn: Art) -> None:
    (lx, ly), (rx, ry) = c.sp.horns
    c.canvas.stamp(horn, lx, ly)
    c.canvas.stamp(horn.mirrored(), rx, ry)


def _crystal_armor(c: _Ctx) -> None:
    def pick(x: int, y: int, ch: str) -> str:
        if (x - y) % 4 == 0:
            return "c"
        if (x + y) % 7 == 0:
            return "W"
        return "C"

    _recolor_torso(c, pick)
    cx, cy, rx, ry = c.sp.torso
    for (x, y) in _contour(c, cx - rx // 2, cx + rx // 2, max(2, rx // 2)):
        c.canvas.stamp(CRYSTAL_SHARD, x, y + 1)


def _leaf_cape(c: _Ctx) -> None:
    def pick(x: int, y: int, ch: str) -> str:
        u = (x + 2 * ((y // 2) % 2)) % 4
        if y % 2 == 1 and u in (2, 3):
            return "v"
        return "J" if (u == 0 and y % 2 == 0) else "V"

    _recolor_torso(c, pick)
    x0, x1, y = c.sp.neck
    for x in range(x0, x1 + 1, 3):
        c.canvas.stamp(LEAF, x, y)


def _contour_spikes(c: _Ctx, spike: Art, step: int = 3) -> None:
    x0, x1 = c.sp.back
    for (x, y) in _contour(c, x0 + 1, x1 - 1, step):
        c.canvas.stamp(spike, x, y + 1)


def _thorn_shell(c: _Ctx) -> None:
    x0, x1 = c.sp.back
    for i, (x, y) in enumerate(_contour(c, x0 + 1, x1 - 1, 3)):
        c.canvas.stamp(THORN if i % 2 == 0 else THORN.mirrored(), x, y + 1)
        if i % 3 == 1:
            c.canvas.put(x + 1, y + 1, c.colors["X"])


def _fin_crest(c: _Ctx) -> None:
    x0, x1 = c.sp.back
    span = max(1, x1 - x0)
    fin: Dict[Point, str] = {}
    for x in range(x0 + 1, x1):
        y = c.top(x)
        if y is None:
            continue
        t = (x - x0) / span
        h = int(round(5 * (1 - abs(2 * t - 0.8)) ** 1.2)) if t < 0.9 else 1
        for k in range(1, h + 1):
            fin[(x, y - k + 1)] = "A" if (x % 2 == 0 and k > 1) else "S"
    rows = _art_from_points(fin)
    if rows:
        c.canvas.stamp(rows[0], rows[1], rows[2])


def _art_from_points(pts: Dict[Point, str]) -> Optional[Tuple[Art, int, int]]:
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    x0, y0 = min(xs), min(ys)
    rows = []
    for y in range(y0, max(ys) + 1):
        rows.append("".join(pts.get((x, y), ".") for x in range(x0, max(xs) + 1)))
    return Art(tuple(rows), 0, 0), x0, y0


def _bubble(c: _Ctx) -> None:
    xs = [p[0] for p in c.body]
    ys = [p[1] for p in c.body]
    cx = (min(xs) + max(xs) + 1) / 2
    cy = (min(ys) + max(ys) + 1) / 2
    r = min(15.6, max(max(xs) - min(xs), max(ys) - min(ys)) / 2 + 2.2)
    inner, rim = c.colors["C"], c.colors["c"]
    fill = mix(inner, "#ffffff", 0.55)
    for y in range(SIZE):
        for x in range(SIZE):
            d = ((x + 0.5 - cx) ** 2 + (y + 0.5 - cy) ** 2) ** 0.5
            if r - 1.0 <= d <= r:
                c.canvas.put(x, y, rim, under=True)
            elif d < r - 1.0 and d >= r - 2.0:
                c.canvas.put(x, y, inner, under=True)
            elif d < r - 2.0:
                c.canvas.put(x, y, fill, under=True)
    # glints
    for dx, dy in ((-0.62, -0.62), (-0.5, -0.74), (-0.72, -0.48)):
        c.canvas.put(int(cx + dx * (r - 2)), int(cy + dy * (r - 2)), c.colors["W"])


def _halo(c: _Ctx) -> None:
    hx, _ = c.sp.head_top
    top = c.head_stack_top()
    c.canvas.stamp(HALO, hx, max(2, top - 2))


def _cloud_tail(c: _Ctx) -> None:
    x, y = c.sp.tail
    c.canvas.stamp(CLOUD_PUFF, x, y)


def _spiky_tail(c: _Ctx) -> None:
    x, y = c.sp.tail
    c.canvas.stamp(SPIKE_CLUSTER, x, y)


def _tree_shell(c: _Ctx) -> None:
    cx = c.sp.torso[0]
    y = c.top(cx)
    if y is not None:
        c.canvas.stamp(TREE, cx, y + 1)


def _crown(c: _Ctx, name: str) -> None:
    hx, hy = c.sp.head_top
    c.canvas.stamp(CROWNS[name], hx, hy + 1)


def _glitch(c: _Ctx) -> None:
    """RGB-split fringe, displaced scanlines and stray pixels (drawn last)."""
    cv = c.canvas
    mask = cv.mask()
    if not mask:
        return
    ys = sorted({y for _, y in mask})
    # displaced slices: two rows shifted sideways
    for k, frac in enumerate((0.35, 0.68)):
        y = ys[int(frac * (len(ys) - 1))] + (c.seed >> k) % 2
        shift = 2 if (c.seed >> (k + 2)) % 2 else -2
        row = list(cv.px[y])
        cv.px[y] = [row[(x - shift) % SIZE] if 0 <= x - shift < SIZE else None for x in range(SIZE)]
    mask = cv.mask()
    for (x, y) in mask:
        cv.put(x - 1, y, c.colors["M"], under=True)
    for (x, y) in mask:
        cv.put(x + 1, y, c.colors["Q"], under=True)
    xs = [p[0] for p in mask]
    x0, x1, y0, y1 = min(xs), max(xs), ys[0], ys[-1]
    for i in range(7):
        h = (c.seed >> (i * 3)) & 0xFFFF
        x = x0 - 2 + h % max(1, x1 - x0 + 5)
        y = y0 + (h // 7) % max(1, y1 - y0 + 1)
        cv.put(x, y, c.colors["MQJ"[i % 3]], under=True)


MutationFn = Callable[[_Ctx], None]

# Drawing stage per mutation, in drawing order within each stage:
# "back" = behind the body, "front" = over the body (before accessories),
# "final" = wraps the finished creature (after accessories and badges).
MUTATION_LAYERS: Dict[str, Tuple[str, MutationFn]] = {
    "fire_wings": ("back", lambda c: _wings(c, FIRE_WING)),
    "storm_wings": ("back", lambda c: _wings(c, STORM_WING)),
    "flame_mane": ("back", _flame_mane),
    "crystal_armor": ("front", _crystal_armor),
    "leaf_cape": ("front", _leaf_cape),
    "fin_crest": ("front", _fin_crest),
    "spiky_shell": ("front", lambda c: _contour_spikes(c, STONE_SPIKE)),
    "thorn_shell": ("front", _thorn_shell),
    "tree_shell": ("front", _tree_shell),
    "spiky_tail": ("front", _spiky_tail),
    "cloud_tail": ("front", _cloud_tail),
    "rock_horns": ("front", lambda c: _horns(c, ROCK_HORN)),
    "lightning_horns": ("front", lambda c: _horns(c, LIGHTNING_HORN)),
    "sea_crown": ("front", lambda c: _crown(c, "sea_crown")),
    "flower_crown": ("front", lambda c: _crown(c, "flower_crown")),
    "sky_crown": ("front", lambda c: _crown(c, "sky_crown")),
    "halo": ("front", _halo),
    "bubble_shell": ("final", _bubble),
    "glitch_aura": ("final", _glitch),
}


def _apply_mutations(ctx: _Ctx, mutations: Set[str], stage: str) -> None:
    for name, (st, fn) in MUTATION_LAYERS.items():
        if st == stage and name in mutations:
            fn(ctx)


# ---- accessories ---------------------------------------------------------


def _glasses(c: _Ctx, dark: bool) -> None:
    cv, k = c.canvas, c.colors["K"]
    (lx, ly), (rx, ry) = c.sp.eyes
    for (ex, ey) in ((lx, ly), (rx, ry)):
        for y in range(ey - 1, ey + 4):
            for x in range(ex - 1, ex + 3):
                edge = y in (ey - 1, ey + 3) or x in (ex - 1, ex + 2)
                if dark and y < ey + 3:
                    cv.put(x, y, k)
                elif edge and not (y in (ey - 1, ey + 3) and x in (ex - 1, ex + 2)):
                    cv.put(x, y, k)
        if dark:
            cv.put(ex, ey, c.colors["w"])
            cv.put(ex + 1, ey + 1, c.colors["g"])
    for x in range(lx + 3, rx - 1):
        cv.put(x, ly + (0 if dark else 1), k)


def _monocle(c: _Ctx) -> None:
    cv = c.canvas
    ex, ey = c.sp.eyes[1]
    gold, dark = c.colors["y"], c.colors["Y"]
    for y in range(ey - 1, ey + 4):
        for x in range(ex - 1, ex + 3):
            edge = y in (ey - 1, ey + 3) or x in (ex - 1, ex + 2)
            corner = y in (ey - 1, ey + 3) and x in (ex - 1, ex + 2)
            if edge and not corner:
                cv.put(x, y, gold)
    for k in range(1, 4):
        cv.put(ex + 2 + (k + 1) // 2, ey + 3 + k, dark)


def _scarf(c: _Ctx) -> None:
    cv = c.canvas
    x0, x1, y = c.sp.neck
    for x in range(x0, x1 + 1):
        for dy in (0, 1):
            cv.put(x, y + dy, c.colors["r" if (x - x0) % 4 == 3 else "R"])
    # hanging end
    tx = x1 - 3 if c.sp.facing == 0 else x0 + 1
    for dy in range(2, 6):
        cv.put(tx, y + dy, c.colors["R"])
        cv.put(tx + 1, y + dy, c.colors["r" if dy % 2 else "R"])
    cv.put(tx, y + 6, c.colors["W"])
    cv.put(tx + 1, y + 6, c.colors["W"])


def _bandana(c: _Ctx) -> None:
    cv = c.canvas
    x0, x1, y = c.sp.neck
    half = (x1 - x0) // 2
    for dy in range(0, half + 1):
        for x in range(x0 + dy, x1 - dy + 1):
            dot = (x + dy) % 3 == 0 and dy % 2 == 1
            cv.put(x, y + dy, c.colors["W" if dot else ("b" if dy == 0 else "B")])


def _bowtie(c: _Ctx) -> None:
    x0, x1, y = c.sp.neck
    c.canvas.stamp(BOWTIE, (x0 + x1) // 2, y)


def _head_accessory(c: _Ctx, name: str) -> None:
    hx, hy = c.sp.head_top
    if name == "bow":
        x1 = c.sp.head_box[2]
        c.canvas.stamp(BOW, min(x1 - 3, hx + 5), hy + 2)
        return
    a, sink = HEAD_ACCESSORIES[name]
    c.canvas.stamp(a, hx, hy + sink)


ACCESSORY_FNS: Dict[str, Callable[[_Ctx], None]] = {
    "tophat": lambda c: _head_accessory(c, "tophat"),
    "beanie": lambda c: _head_accessory(c, "beanie"),
    "wizard_hat": lambda c: _head_accessory(c, "wizard_hat"),
    "party_hat": lambda c: _head_accessory(c, "party_hat"),
    "bow": lambda c: _head_accessory(c, "bow"),
    "glasses": lambda c: _glasses(c, dark=False),
    "sunglasses": lambda c: _glasses(c, dark=True),
    "monocle": _monocle,
    "scarf": _scarf,
    "bowtie": _bowtie,
    "bandana": _bandana,
}
# neck first, then face, then head (hats overlap everything)
_ACCESSORY_ORDER = (
    "scarf", "bandana", "bowtie", "glasses", "sunglasses", "monocle",
    "bow", "beanie", "tophat", "party_hat", "wizard_hat",
)


def _badge_crown(c: _Ctx) -> None:
    hx, _ = c.sp.head_top
    c.canvas.stamp(CHAMPION_CROWN, hx, c.head_stack_top() + 1)


def _badge_bandage(c: _Ctx) -> None:
    x, y = c.sp.cheek
    c.canvas.stamp(BANDAGE, x, y)


BADGE_FNS: Dict[str, Callable[[_Ctx], None]] = {
    "champion_crown": _badge_crown,
    "bandage": _badge_bandage,
}


# ---- public API ----------------------------------------------------------


MAX_PAINT = 256
_HEX6 = re.compile(r"^#[0-9a-fA-F]{6}$")
_HEX3 = re.compile(r"^#[0-9a-fA-F]{3}$")


def parse_paint(paint: object) -> Dict[Point, Optional[str]]:
    """Validate an untrusted ``paint`` dict ``{"x,y": "#rrggbb" | None}``.

    Only the first ``MAX_PAINT`` keys in sorted order are considered;
    malformed keys, out-of-range coordinates and non-hex colours are
    silently ignored.  ``None`` erases the pixel to transparent.
    """
    out: Dict[Point, Optional[str]] = {}
    if not isinstance(paint, dict):
        return out
    try:
        keys = sorted(k for k in paint if isinstance(k, str))[:MAX_PAINT]
    except TypeError:
        return out
    for key in keys:
        parts = key.split(",")
        if len(parts) != 2 or not all(p.strip().isascii() and p.strip().isdigit() for p in parts):
            continue
        x, y = int(parts[0]), int(parts[1])
        if not (0 <= x < SIZE and 0 <= y < SIZE):
            continue
        val = paint[key]
        if val is None:
            out[(x, y)] = None
        elif isinstance(val, str) and (_HEX6.match(val) or _HEX3.match(val)):
            out[(x, y)] = to_hex(parse_hex(val))
    return out


def _seed(*parts: str) -> int:
    return int(hashlib.sha256("|".join(parts).encode()).hexdigest()[:12], 16)


def _compose(appearance: dict, eyes_override: Optional[str] = None) -> _Ctx:
    sid = _species_id(appearance)
    sp = SPECIES_ART[sid]
    colors = palette_map(_resolve_palette(appearance, sid))
    canvas = Canvas(colors)
    body = {(x, y) for y, row in enumerate(sp.grid) for x, ch in enumerate(row) if ch != "."}
    mutations = set(_list(appearance, "mutations"))
    # one accessory per slot, first one listed wins
    used: Set[str] = set()
    chosen: List[str] = []
    for name in _list(appearance, "accessories"):
        slot = content.ACCESSORIES.get(name)
        if name in ACCESSORY_FNS and slot and slot not in used:
            used.add(slot)
            chosen.append(name)
    ctx = _Ctx(sp, canvas, colors, body, tuple(chosen), _seed(sid, *sorted(mutations)))

    # 1. back effects
    _apply_mutations(ctx, mutations, "back")
    # 2. body
    for y, row in enumerate(sp.grid):
        for x, ch in enumerate(row):
            if ch != ".":
                canvas.put(x, y, colors[ch])
    # 3. eyes
    style = eyes_override or str(appearance.get("eyes") or "round")
    eye = EYE_ART.get(style, EYE_ART["round"])
    for i, (ex, ey) in enumerate(sp.eyes):
        rows = eye
        if i == 1 and style in _EYE_MIRROR:
            rows = tuple(r[::-1] for r in eye)
        brow = EYE_BROWS.get(style)
        if brow:
            rows = ((brow[::-1] if i == 1 else brow),) + rows
            ey -= 1
        for j, r in enumerate(rows):
            for k, ch in enumerate(r):
                if ch != ".":
                    canvas.put(ex + k, ey + j, colors[ch])
                    if ch == "E":
                        ctx.eyes.add((ex + k, ey + j))
    # 4. body mutations
    _apply_mutations(ctx, mutations, "front")
    # 5. accessories
    for name in _ACCESSORY_ORDER:
        if name in chosen:
            ACCESSORY_FNS[name](ctx)
    # 6. user paint (pixel-level edits), then badges on top
    for (x, y), col in parse_paint(appearance.get("paint")).items():
        canvas.px[y][x] = col
    # 7. badges
    for name in _list(appearance, "badges"):
        if name in BADGE_FNS:
            BADGE_FNS[name](ctx)
    # 8. aura-like effects that wrap everything
    _apply_mutations(ctx, mutations, "final")
    return ctx


def compose(appearance: dict) -> Grid:
    """Compose a creature into a 32x32 grid of ``#rrggbb`` / ``None``.

    Unknown species fall back to Emberkit; unknown cosmetics are ignored and
    invalid colours fall back to the species palette, so rendering an
    untrusted snapshot never raises.
    """
    return _compose(appearance).canvas.px


def eye_points(appearance: dict) -> Set[Point]:
    """Pixels painted with the eye colour (used to keep eyes when downsampling)."""
    return set(_compose(appearance).eyes)


def frames(appearance: dict, n: int = 2) -> List[Grid]:
    """Idle animation: odd frames squash the upper body 1px (a breathing
    bob); with ``n >= 4`` the last frame blinks."""
    base = _compose(appearance)
    neck_y = base.sp.neck[2]
    blink = _compose(appearance, eyes_override="sleepy").canvas.px if n >= 4 else None
    out: List[Grid] = []
    for i in range(max(1, n)):
        g = blink if (blink is not None and i == n - 1) else base.canvas.px
        if i % 2 == 1:
            g = [[None] * SIZE] + [list(r) for r in g[:neck_y]] + [list(r) for r in g[neck_y + 1:]]
        else:
            g = [list(r) for r in g]
        out.append(g)
    return out


def mirror(grid: Grid) -> Grid:
    return [list(reversed(row)) for row in grid]


def bbox(grid: Grid) -> Optional[Tuple[int, int, int, int]]:
    """(x0, y0, x1, y1) inclusive bounds of the opaque pixels, or None."""
    pts = [(x, y) for y, row in enumerate(grid) for x, c in enumerate(row) if c is not None]
    if not pts:
        return None
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def default_appearance(species_id: str) -> dict:
    sp = content.SPECIES[species_id]
    return {"species": species_id, "palette": dict(sp.palette), "eyes": "round",
            "accessories": [], "mutations": [], "badges": []}
