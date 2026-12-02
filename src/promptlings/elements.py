"""Element type chart.

Multipliers: 2.0 super effective, 0.5 resisted, 0.25 hopeless, 1.0 otherwise.
The rare *glitch* element hits everything for x1.25 and takes x1.0 from everything.
"""

from __future__ import annotations

ELEMENTS = ("ember", "tide", "bloom", "stone", "volt", "gale", "glitch", "neutral")

ELEMENT_EMOJI = {
    "ember": "🔥", "tide": "💧", "bloom": "🌿", "stone": "🪨",
    "volt": "⚡", "gale": "🌪️", "glitch": "👾", "neutral": "⭐",
}

# _CHART[attacker][defender] = multiplier (missing entries are 1.0)
_CHART: dict[str, dict[str, float]] = {
    "ember": {"bloom": 2.0, "gale": 2.0, "tide": 0.5, "stone": 0.25, "ember": 0.5},
    "tide": {"ember": 2.0, "stone": 2.0, "bloom": 0.5, "tide": 0.5},
    "bloom": {"tide": 2.0, "stone": 2.0, "ember": 0.5, "gale": 0.5, "bloom": 0.5},
    "stone": {"ember": 2.0, "volt": 2.0, "gale": 2.0, "tide": 0.5, "bloom": 0.5},
    "volt": {"tide": 2.0, "gale": 2.0, "stone": 0.25, "bloom": 0.5, "volt": 0.5},
    "gale": {"bloom": 2.0, "ember": 1.0, "stone": 0.5, "volt": 0.5},
    "neutral": {"stone": 0.5},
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
    ("stone", "gale"): "can't be blown away",
    ("stone", "ember"): "smothers the fire",
    ("volt", "stone"): "is grounded harmlessly",
    ("volt", "tide"): "electrifies the water",
    ("volt", "gale"): "rides the storm clouds",
    ("gale", "bloom"): "strips the leaves bare",
    ("gale", "stone"): "breaks against the boulder",
}


def effectiveness(attack: str, defend: str) -> float:
    if attack == "glitch":
        return 1.25
    return _CHART.get(attack, {}).get(defend, 1.0)


def describe(mult: float) -> str:
    if mult >= 2.0:
        return "super effective"
    if mult > 1.0:
        return "glitchy-effective"
    if mult <= 0.25:
        return "hopeless"
    if mult < 1.0:
        return "not very effective"
    return ""
