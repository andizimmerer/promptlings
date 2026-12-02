"""Element type chart.

Multipliers: 1.6 super effective, 0.6 resisted, 0.25 hopeless, 1.0 otherwise.
The rare *glitch* element hits everything for x1.25 and takes x1.0 from everything.
"""

from __future__ import annotations

ELEMENTS = ("ember", "tide", "bloom", "stone", "volt", "gale", "glitch", "neutral")

ELEMENT_EMOJI = {
    "ember": "🔥", "tide": "💧", "bloom": "🌿", "stone": "🪨",
    "volt": "⚡", "gale": "🌪️", "glitch": "👾", "neutral": "⭐",
}

SUPER, RESIST, HOPELESS = 1.6, 0.6, 0.25

# _CHART[attacker][defender] = multiplier (missing entries are 1.0)
_CHART: dict[str, dict[str, float]] = {
    "ember": {"bloom": SUPER, "gale": SUPER, "tide": RESIST, "stone": HOPELESS, "ember": RESIST},
    "tide": {"ember": SUPER, "stone": SUPER, "bloom": RESIST, "tide": RESIST},
    "bloom": {"tide": SUPER, "stone": SUPER, "ember": RESIST, "gale": RESIST, "bloom": RESIST},
    "stone": {"ember": SUPER, "volt": SUPER, "tide": RESIST, "bloom": RESIST},
    "volt": {"tide": SUPER, "gale": SUPER, "stone": HOPELESS, "volt": RESIST},
    "gale": {"bloom": SUPER, "tide": SUPER, "stone": RESIST, "volt": RESIST},
}

# Short flavor lines used in battle commentary, keyed by (attacker, defender).
MATCHUP_FLAVOR = {
    ("ember", "stone"): "barely warms the granite hide",
    ("ember", "tide"): "fizzles into steam",
    ("ember", "bloom"): "sets the leaves ablaze",
    ("ember", "gale"): "is fanned into a firestorm by the wind",
    ("tide", "ember"): "douses the flames",
    ("tide", "stone"): "erodes the rock",
    ("bloom", "tide"): "drinks up the water",
    ("bloom", "stone"): "cracks the rock with roots",
    ("bloom", "ember"): "withers in the heat",
    ("stone", "volt"): "grounds the current",
    ("stone", "ember"): "smothers the fire",
    ("volt", "stone"): "is grounded harmlessly",
    ("volt", "tide"): "electrifies the water",
    ("volt", "gale"): "rides the storm clouds",
    ("gale", "bloom"): "strips the leaves bare",
    ("gale", "stone"): "breaks against the boulder",
    ("gale", "tide"): "whips the water into spray",
}


def effectiveness(attack: str, defend: str) -> float:
    if attack == "glitch":
        return 1.25
    return _CHART.get(attack, {}).get(defend, 1.0)


def describe(mult: float) -> str:
    if mult >= SUPER:
        return "super effective"
    if mult > 1.0:
        return "glitchy-effective"
    if mult <= 0.25:
        return "hopeless"
    if mult < 1.0:
        return "not very effective"
    return ""
