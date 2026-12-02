"""Turn a free-text appearance description into customization changes.

The parser handles what maps onto presets (colors per body part, eye styles,
accessories, a name). Everything else is returned as ``leftover`` so the agent
can paint it onto the sprite pixel by pixel (see ``parse_paint``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from promptlings import content

CANVAS = 32
MAX_PAINT = 256
MAX_DESCRIPTION = 280

ACCESSORY_WORDS = {
    "top hat": "tophat", "tophat": "tophat", "beanie": "beanie", "wizard hat": "wizard_hat",
    "witch hat": "wizard_hat", "party hat": "party_hat", "bow tie": "bowtie", "bowtie": "bowtie",
    "sunglasses": "sunglasses", "shades": "sunglasses", "glasses": "glasses", "specs": "glasses",
    "spectacles": "glasses", "monocle": "monocle", "scarf": "scarf", "bandana": "bandana",
    "bandanna": "bandana", "bow": "bow", "ribbon": "bow",
}
EYE_WORDS = {
    "sleepy": "sleepy", "tired": "sleepy", "drowsy": "sleepy", "lazy": "sleepy",
    "sparkly": "sparkle", "sparkle": "sparkle", "sparkling": "sparkle", "starry": "sparkle",
    "shiny": "sparkle", "fierce": "fierce", "angry": "fierce", "grumpy": "fierce",
    "mean": "fierce", "menacing": "fierce", "spooky": "fierce", "round": "round", "big": "round",
}
# body-part words -> palette slot
PART_WORDS = {
    "primary": ("body", "fur", "skin", "shell", "scales", "feathers", "coat", "main", "one",
                "fox", "armadillo", "axolotl", "turtle", "owl", "owlet", "ferret", "creature", "guy",
                "buddy", "pet", "critter", "fella"),
    "secondary": ("belly", "tummy", "chest", "spots", "stripes", "markings", "underside", "face"),
    "accent": ("accent", "accents", "details", "tail", "ears", "cheeks", "tips", "crest", "fins", "gills"),
    "eyes": ("eye", "eyes"),
}
_PART_OF = {w: slot for slot, words in PART_WORDS.items() for w in words}
_COLOR_RE = r"#[0-9a-fA-F]{6}|" + "|".join(sorted(content.NAMED_COLORS, key=len, reverse=True))
_FILLER = {"a", "an", "the", "and", "with", "has", "have", "it", "its", "is", "of", "in", "on",
           "very", "little", "tiny", "small", "big", "make", "me", "my", "please", "colored",
           "coloured", "wearing", "wears", "eyes", "eye", "but", "also", "to", "be", "some"}


@dataclass
class Interpretation:
    name: str | None = None
    colors: dict = field(default_factory=dict)  # palette slot -> color string
    eyes: str | None = None
    accessories: list = field(default_factory=list)
    leftover: str = ""

    def applied(self) -> list[str]:
        out = [f"name {self.name}"] if self.name else []
        out += [f"{slot} {color}" for slot, color in self.colors.items()]
        out += [f"{self.eyes} eyes"] if self.eyes else []
        return out + [a.replace("_", " ") for a in self.accessories]


def interpret(text: str) -> Interpretation:
    """Best-effort mapping of a description onto presets; unmatched words go to ``leftover``."""
    res = Interpretation()
    rest = f" {text.strip()} "

    m = re.search(r"\b(?:named|called|name it|name him|name her|name them)\s+\"?([A-Za-z][\w' -]{0,23}?)\"?(?=[,.;!]|\s+(?:with|and|who|that)\b|\s*$)", rest, re.I)
    if m:
        res.name = m.group(1).strip()
        rest = rest.replace(m.group(0), " ")

    for phrase, acc in sorted(ACCESSORY_WORDS.items(), key=lambda kv: -len(kv[0])):
        pat = re.compile(rf"\b{re.escape(phrase)}s?\b", re.I)
        if pat.search(rest):
            if acc not in res.accessories and all(
                    content.ACCESSORIES[a] != content.ACCESSORIES[acc] for a in res.accessories):
                res.accessories.append(acc)
            rest = pat.sub(" ", rest)

    unassigned = []
    for m in list(re.finditer(rf"\b({_COLOR_RE})\b(?:[\s-]+(\w+))?", rest, re.I)):
        color, after = m.group(1).lower(), (m.group(2) or "").lower()
        before = rest[:m.start()].split()[-1:] or [""]
        if after and after not in _PART_OF and after not in _FILLER:
            continue  # "red lightning scar": the color belongs to a detail, leave it for painting
        consumed = m.group(0) if after in _PART_OF else m.group(1)
        slot = _PART_OF.get(after) or _PART_OF.get(before[0].lower())
        if slot and slot not in res.colors:
            res.colors[slot] = color
        else:
            unassigned.append(color)
        rest = rest.replace(consumed, " ", 1)
    for slot in ("primary", "secondary", "accent"):
        if unassigned and slot not in res.colors:
            res.colors[slot] = unassigned.pop(0)

    for word, style in EYE_WORDS.items():
        if re.search(rf"\b{word}\b", rest, re.I) and (style != "round" or re.search(r"\beyes?\b", text, re.I)):
            res.eyes = res.eyes or style
            rest = re.sub(rf"\b{word}\b", " ", rest, flags=re.I)

    words = [w for w in re.findall(r"[\w'-]+", rest) if w.lower() not in _FILLER and w.lower() not in _PART_OF]
    res.leftover = " ".join(words) if words else ""
    return res


def parse_paint(spec: str) -> dict[str, str | None]:
    """Parse ``"x,y=#hex x1-x2,y1-y2=#hex x,y=none"`` into ``{"x,y": "#hex" | None}``."""
    out: dict[str, str | None] = {}
    for item in spec.split():
        m = re.fullmatch(r"(\d+)(?:-(\d+))?,(\d+)(?:-(\d+))?=(#[0-9a-fA-F]{6}|none|erase)", item)
        if not m:
            raise ValueError(f"bad paint {item!r}; use x,y=#rrggbb, x1-x2,y1-y2=#rrggbb or x,y=none")
        x1, x2, y1, y2 = (int(g) if g else None for g in m.group(1, 2, 3, 4))
        x2, y2 = x2 if x2 is not None else x1, y2 if y2 is not None else y1
        if not (0 <= min(x1, x2) and max(x1, x2) < CANVAS and 0 <= min(y1, y2) and max(y1, y2) < CANVAS):
            raise ValueError(f"paint {item!r} is outside the {CANVAS}x{CANVAS} canvas")
        color = None if m.group(5).lower() in ("none", "erase") else m.group(5).lower()
        for x in range(min(x1, x2), max(x1, x2) + 1):
            for y in range(min(y1, y2), max(y1, y2) + 1):
                out[f"{x},{y}"] = color
    return out
