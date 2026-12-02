"""Game content: species, skill trees, cosmetics.

Requirements are in disjunctive normal form: ``requires`` is a list of
alternatives, each alternative a list of conditions that must *all* hold.
A condition is ``(family, metric, threshold)``; see ``models.FAMILIES``.
Metrics: input (all prompt tokens incl. cache), output, cache_read,
messages, active_days.

Thresholds are tuned for a heavy user (~90k output / ~9M input tokens a day):
tier 1 ≈ a day, tier 2 ≈ a few days, tier 3 ≈ two weeks, capstone ≈ six weeks.
"""

from __future__ import annotations

from dataclasses import dataclass, field

CONTENT_VERSION = 1

Cond = tuple[str, str, int]

K, M = 1_000, 1_000_000

# ---- requirement helpers -------------------------------------------------

OUT = {1: 50 * K, 2: 250 * K, 3: 1 * M, 4: 4 * M}
INP = {1: 5 * M, 2: 30 * M, 3: 120 * M, 4: 500 * M}
MSG = {1: 300, 2: 1500, 3: 5000}
DAYS = {1: 3, 2: 10, 3: 25}


def power(t: int) -> list[list[Cond]]:
    """Raw output on the heavy hitters: Opus or OpenAI/Codex."""
    return [[("opus", "output", OUT[t])], [("openai", "output", OUT[t])]]


def endurance(t: int) -> list[list[Cond]]:
    """Long context work: input on Sonnet or OpenAI/Codex."""
    return [[("sonnet", "input", INP[t])], [("openai", "input", INP[t])]]


def mastery(t: int) -> list[list[Cond]]:
    """Consistency: messages and active days on any model."""
    return [[("any", "messages", MSG[t]), ("any", "active_days", DAYS[t])]]


def capstone() -> list[list[Cond]]:
    return [[("any", "output", OUT[4])], [("any", "input", INP[4])]]


# ---- data classes --------------------------------------------------------


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    element: str
    kind: str  # attack | buff | heal | passive
    power: int = 0
    accuracy: int = 100
    effect: dict | None = None
    tier: int = 0  # 0 = starter, 1-3 = branch tiers, 4 = capstone, 5 = secret
    branch: str = "start"  # start | power | endurance | mastery | capstone | secret
    prereqs: tuple[str, ...] = ()
    requires: tuple = ()  # DNF, see module docstring; empty = always unlocked
    mutation: str | None = None
    flavor: str = ""

    def battle_dict(self) -> dict:
        """The subset embedded in battle snapshots (keeps old replays valid)."""
        return {
            "id": self.id, "name": self.name, "element": self.element,
            "kind": self.kind, "power": self.power, "accuracy": self.accuracy,
            "effect": dict(self.effect) if self.effect else None,
        }


@dataclass(frozen=True)
class Species:
    id: str
    name: str
    element: str
    blurb: str
    base: dict  # hp, atk, def, spd
    palette: dict  # primary, secondary, accent, eyes
    skills: tuple[Skill, ...] = field(default_factory=tuple)

    def skill(self, skill_id: str) -> Skill:
        for s in self.skills:
            if s.id == skill_id:
                return s
        raise KeyError(skill_id)


# Effect vocabulary understood by the battle engine:
#   burn{chance,turns}       target loses battle.BURN_PCT% (4%) of max HP per turn
#   soak{chance,turns}       target speed -30%
#   root{chance,turns}       target has 35% chance to lose its turn
#   stun{chance}             target skips its next turn
#   drain{ratio}             heal ratio * damage dealt
#   recoil{ratio}            take ratio * damage dealt
#   multi{min,max}           hit min..max times (power is per hit)
#   shield{pct}              absorb pct% of max HP
#   heal{pct}                restore pct% of max HP
#   stat{stat,stages,target,turns}  +/- stages (each 25%) to atk/def/spd
#   dodge{turns}             50% evasion for turns
#   crit{bonus}              extra crit chance (percent points)
#   passive: thorns{pct}, regen{pct}, resist{element}, sturdy{}, first_strike{}


def _starter(sp: str, name: str, element: str, power_: int, flavor: str) -> list[Skill]:
    return [
        Skill(f"{sp}.headbutt", "Headbutt", "neutral", "attack", 40, 100,
              flavor="A trusty bonk."),
        Skill(f"{sp}.{name.lower().replace(' ', '_')}", name, element, "attack",
              power_, 95, flavor=flavor),
    ]


def _tree(sp: str, nodes: list[tuple]) -> list[Skill]:
    """nodes: (key, name, element, kind, power, acc, effect, tier, branch,
    prereq_keys, requires, mutation, flavor)"""
    out = []
    for (key, name, el, kind, pw, acc, eff, tier, branch, pre, req, mut, flav) in nodes:
        out.append(Skill(
            id=f"{sp}.{key}", name=name, element=el, kind=kind, power=pw,
            accuracy=acc, effect=eff, tier=tier, branch=branch,
            prereqs=tuple(f"{sp}.{p}" for p in pre),
            requires=tuple(tuple(alt) for alt in req), mutation=mut, flavor=flav,
        ))
    return out


# ---- species -------------------------------------------------------------

EMBERKIT = Species(
    "emberkit", "Emberkit", "ember",
    "A fox cub whose tail tip never stops smoldering. Gets hotter the more you prompt.",
    {"hp": 70, "atk": 85, "def": 55, "spd": 80},
    {"primary": "#e8622c", "secondary": "#ffd9a8", "accent": "#ffcc33", "eyes": "#2b1a12"},
    tuple(_starter("emberkit", "Ember Nip", "ember", 50, "A hot little bite.") + _tree("emberkit", [
        ("fire_breath", "Fire Breath", "ember", "attack", 70, 95, {"burn": {"chance": 30, "turns": 3}}, 1, "power", [], power(1), None,
         "A gout of flame. Devastating against leaves, useless against rock."),
        ("flame_mane", "Flame Mane", "ember", "buff", 0, 100, {"stat": {"stat": "atk", "stages": 1, "target": "self", "turns": 3}}, 2, "power", ["fire_breath"], power(2), "flame_mane",
         "Its fur ignites into a roaring mane."),
        ("inferno", "Inferno", "ember", "attack", 110, 80, {"burn": {"chance": 50, "turns": 3}, "recoil": {"ratio": 0.15}}, 3, "power", ["flame_mane"], power(3), None,
         "Everything burns. Including a bit of itself."),
        ("smoke_screen", "Smoke Screen", "ember", "buff", 0, 100, {"dodge": {"turns": 2}}, 1, "endurance", [], endurance(1), None,
         "Hard to hit what you can't see."),
        ("kindle", "Kindle", "ember", "heal", 0, 100, {"heal": {"pct": 30}}, 2, "endurance", ["smoke_screen"], endurance(2), None,
         "Stokes its inner coals back to life."),
        ("cinder_coat", "Cinder Coat", "ember", "passive", 0, 100, {"thorns": {"pct": 12}}, 3, "endurance", ["kindle"], endurance(3), "spiky_tail",
         "Its tail grows smoldering spikes that singe attackers."),
        ("quick_pounce", "Quick Pounce", "neutral", "attack", 55, 100, {"crit": {"bonus": 20}}, 1, "mastery", [], mastery(1), None,
         "Fox reflexes."),
        ("ember_dance", "Ember Dance", "ember", "attack", 30, 90, {"multi": {"min": 2, "max": 4}}, 2, "mastery", ["quick_pounce"], mastery(2), None,
         "A twirling flurry of sparks."),
        ("first_spark", "First Spark", "ember", "passive", 0, 100, {"first_strike": {}}, 3, "mastery", ["ember_dance"], mastery(3), None,
         "Always moves first in the opening round."),
        ("phoenix_rush", "Phoenix Rush", "ember", "attack", 130, 90, {"drain": {"ratio": 0.3}}, 4, "capstone", ["inferno", "cinder_coat"], capstone(), "fire_wings",
         "Wings of fire unfurl. It rises from every setback."),
        ("stack_overflow", "Stack Overflow", "glitch", "attack", 90, 85, {"stun": {"chance": 30}}, 5, "secret", [], [[("haiku", "output", 100 * K)]], "glitch_aura",
         "Secret: 100k output tokens on Claude Haiku. The flames start rendering in the wrong colors."),
    ])),
)

PEBBLOP = Species(
    "pebblop", "Pebblop", "stone",
    "A round armadillo of river stones. Slow to anger, impossible to move.",
    {"hp": 90, "atk": 70, "def": 85, "spd": 40},
    {"primary": "#8a8f98", "secondary": "#c9c2b3", "accent": "#5fb3a1", "eyes": "#1d1f24"},
    tuple(_starter("pebblop", "Pebble Toss", "stone", 50, "Flicks a pebble with surprising aim.") + _tree("pebblop", [
        ("rockslide", "Rockslide", "stone", "attack", 75, 90, {"stun": {"chance": 15}}, 1, "power", [], power(1), None,
         "Brings down half a hillside."),
        ("rock_horns", "Rock Horns", "stone", "buff", 0, 100, {"stat": {"stat": "atk", "stages": 2, "target": "self", "turns": 3}}, 2, "power", ["rockslide"], power(2), "rock_horns",
         "Sprouts a pair of granite horns."),
        ("meteor_drop", "Meteor Drop", "stone", "attack", 115, 80, None, 3, "power", ["rock_horns"], power(3), None,
         "Curls into a ball and falls from the sky."),
        ("harden", "Harden", "stone", "buff", 0, 100, {"stat": {"stat": "def", "stages": 2, "target": "self", "turns": 3}}, 1, "endurance", [], endurance(1), None,
         "Becomes even more rock."),
        ("bedrock", "Bedrock", "stone", "buff", 0, 100, {"shield": {"pct": 30}}, 2, "endurance", ["harden"], endurance(2), None,
         "Anchors itself to the core of the earth."),
        ("crystal_armor", "Crystal Armor", "stone", "passive", 0, 100, {"resist": {"element": "tide"}}, 3, "endurance", ["bedrock"], endurance(3), "crystal_armor",
         "Quartz plates grow over its shell. Water just beads off."),
        ("tremor", "Tremor", "stone", "attack", 50, 100, {"stat": {"stat": "spd", "stages": -1, "target": "foe", "turns": 3}}, 1, "mastery", [], mastery(1), None,
         "The ground shakes. Everyone slows down."),
        ("roll_out", "Roll Out", "stone", "attack", 30, 90, {"multi": {"min": 2, "max": 5}}, 2, "mastery", ["tremor"], mastery(2), None,
         "Builds momentum with every bounce."),
        ("sturdy", "Sturdy", "stone", "passive", 0, 100, {"sturdy": {}}, 3, "mastery", ["roll_out"], mastery(3), None,
         "Survives one knockout blow with 1 HP."),
        ("tectonic_slam", "Tectonic Slam", "stone", "attack", 140, 85, {"stun": {"chance": 25}}, 4, "capstone", ["meteor_drop", "crystal_armor"], capstone(), "spiky_shell",
         "Its shell erupts into spikes as the continents shift."),
        ("cache_quake", "Cache Quake", "glitch", "attack", 95, 90, {"stat": {"stat": "def", "stages": -1, "target": "foe", "turns": 3}}, 5, "secret", [], [[("any", "cache_read", 1_000 * M)]], "glitch_aura",
         "Secret: 1 billion cache-read tokens. Reality reads from a stale cache."),
    ])),
)

DRIZZLET = Species(
    "drizzlet", "Drizzlet", "tide",
    "A cheerful axolotl that hums while it swims through your context window.",
    {"hp": 85, "atk": 70, "def": 70, "spd": 65},
    {"primary": "#5aa9e6", "secondary": "#ffc6d9", "accent": "#e8f6ff", "eyes": "#16233a"},
    tuple(_starter("drizzlet", "Splash", "tide", 50, "Mostly enthusiasm, some water.") + _tree("drizzlet", [
        ("water_jet", "Water Jet", "tide", "attack", 70, 95, {"soak": {"chance": 40, "turns": 2}}, 1, "power", [], power(1), None,
         "A pressurized blast. Puts out fires instantly."),
        ("fin_crest", "Fin Crest", "tide", "buff", 0, 100, {"stat": {"stat": "spd", "stages": 2, "target": "self", "turns": 3}}, 2, "power", ["water_jet"], power(2), "fin_crest",
         "Grows a sleek dorsal fin."),
        ("tidal_wave", "Tidal Wave", "tide", "attack", 110, 85, {"soak": {"chance": 50, "turns": 3}}, 3, "power", ["fin_crest"], power(3), None,
         "Summons the whole ocean."),
        ("bubble_shield", "Bubble Shield", "tide", "buff", 0, 100, {"shield": {"pct": 25}}, 1, "endurance", [], endurance(1), "bubble_shell",
         "Wraps itself in a wobbly bubble."),
        ("mist_veil", "Mist Veil", "tide", "buff", 0, 100, {"dodge": {"turns": 2}}, 2, "endurance", ["bubble_shield"], endurance(2), None,
         "Dissolves into fog."),
        ("regenerate", "Regenerate", "tide", "passive", 0, 100, {"regen": {"pct": 5}}, 3, "endurance", ["mist_veil"], endurance(3), None,
         "Axolotls regrow everything. Heals a little every turn."),
        ("whirlpool", "Whirlpool", "tide", "attack", 45, 100, {"root": {"chance": 50, "turns": 2}}, 1, "mastery", [], mastery(1), None,
         "Traps the foe in a spinning current."),
        ("drain_tide", "Drain Tide", "tide", "attack", 65, 95, {"drain": {"ratio": 0.5}}, 2, "mastery", ["whirlpool"], mastery(2), None,
         "Pulls strength back with the undertow."),
        ("still_water", "Still Water", "tide", "passive", 0, 100, {"resist": {"element": "volt"}}, 3, "mastery", ["drain_tide"], mastery(3), None,
         "Pure water doesn't conduct. Volt attacks are halved."),
        ("leviathan_call", "Leviathan Call", "tide", "attack", 135, 90, {"stun": {"chance": 20}}, 4, "capstone", ["tidal_wave", "regenerate"], capstone(), "sea_crown",
         "Something enormous answers from the deep."),
        ("context_flood", "Context Flood", "glitch", "attack", 85, 90, {"root": {"chance": 40, "turns": 2}}, 5, "secret", [], [[("haiku", "input", 20 * M)]], "glitch_aura",
         "Secret: 20M input tokens on Claude Haiku. Too many tokens, nowhere to put them."),
    ])),
)

MOSSNAP = Species(
    "mossnap", "Mossnap", "bloom",
    "A tiny turtle with a garden on its back. Every token waters it a little.",
    {"hp": 90, "atk": 65, "def": 85, "spd": 50},
    {"primary": "#5cb85c", "secondary": "#a67c52", "accent": "#ff8fb1", "eyes": "#1b2b14"},
    tuple(_starter("mossnap", "Vine Snap", "bloom", 50, "A quick whip of ivy.") + _tree("mossnap", [
        ("razor_leaf", "Razor Leaf", "bloom", "attack", 70, 95, {"crit": {"bonus": 15}}, 1, "power", [], power(1), None,
         "Leaves sharp enough to slice river stones."),
        ("thorn_growth", "Thorn Growth", "bloom", "buff", 0, 100, {"stat": {"stat": "atk", "stages": 1, "target": "self", "turns": 3}}, 2, "power", ["razor_leaf"], power(2), "thorn_shell",
         "Its shell sprouts brambles."),
        ("solar_beam", "Solar Beam", "bloom", "attack", 120, 85, None, 3, "power", ["thorn_growth"], power(3), None,
         "Photosynthesis, weaponized."),
        ("leaf_cape", "Leaf Cape", "bloom", "buff", 0, 100, {"stat": {"stat": "def", "stages": 2, "target": "self", "turns": 3}}, 1, "endurance", [], endurance(1), "leaf_cape",
         "Drapes itself in a cloak of leaves."),
        ("photosynthesis", "Photosynthesis", "bloom", "heal", 0, 100, {"heal": {"pct": 30}}, 2, "endurance", ["leaf_cape"], endurance(2), None,
         "A quick sunbath. Much better."),
        ("deep_roots", "Deep Roots", "bloom", "passive", 0, 100, {"regen": {"pct": 3}}, 3, "endurance", ["photosynthesis"], endurance(3), None,
         "Draws strength from the soil every turn."),
        ("tangle", "Tangle", "bloom", "attack", 40, 100, {"root": {"chance": 60, "turns": 2}}, 1, "mastery", [], mastery(1), None,
         "Vines wrap around the foe's legs."),
        ("spore_cloud", "Spore Cloud", "bloom", "attack", 35, 90, {"stun": {"chance": 40}}, 2, "mastery", ["tangle"], mastery(2), None,
         "A sleepy puff of pollen."),
        ("flower_crown", "Flower Crown", "bloom", "passive", 0, 100, {"thorns": {"pct": 8}}, 3, "mastery", ["spore_cloud"], mastery(3), "flower_crown",
         "Blooms a crown of thorny roses. Look, don't touch."),
        ("world_tree", "World Tree", "bloom", "attack", 130, 90, {"drain": {"ratio": 0.4}}, 4, "capstone", ["solar_beam", "deep_roots"], capstone(), "tree_shell",
         "A whole ancient tree grows from its shell."),
        ("garbage_collect", "Garbage Collect", "glitch", "heal", 0, 100, {"heal": {"pct": 50}}, 5, "secret", [], [[("any", "active_days", 40)]], "glitch_aura",
         "Secret: active on 40 different days. Frees up all that unused memory."),
    ])),
)

SPARKOWL = Species(
    "sparkowl", "Sparkowl", "volt",
    "A static-charged owlet. Its feathers crackle whenever a build finishes.",
    {"hp": 70, "atk": 92, "def": 58, "spd": 95},
    {"primary": "#f5c518", "secondary": "#3b3f58", "accent": "#7fe7ff", "eyes": "#111111"},
    tuple(_starter("sparkowl", "Static Peck", "volt", 50, "Zap. Ow.") + _tree("sparkowl", [
        ("thunder_dive", "Thunder Dive", "volt", "attack", 75, 90, {"stun": {"chance": 20}}, 1, "power", [], power(1), None,
         "A lightning-fast dive. Useless against stone. Stone doesn't care."),
        ("lightning_horns", "Lightning Horns", "volt", "buff", 0, 100, {"crit": {"bonus": 25}, "stat": {"stat": "atk", "stages": 1, "target": "self", "turns": 3}}, 2, "power", ["thunder_dive"], power(2), "lightning_horns",
         "Its ear tufts turn into crackling horns."),
        ("thunderstorm", "Thunderstorm", "volt", "attack", 115, 80, {"stun": {"chance": 30}}, 3, "power", ["lightning_horns"], power(3), None,
         "Brings its own weather."),
        ("charge_up", "Charge Up", "volt", "buff", 0, 100, {"stat": {"stat": "spd", "stages": 1, "target": "self", "turns": 3}, "shield": {"pct": 15}}, 1, "endurance", [], endurance(1), None,
         "Stores static for later."),
        ("static_field", "Static Field", "volt", "passive", 0, 100, {"thorns": {"pct": 10}}, 2, "endurance", ["charge_up"], endurance(2), None,
         "Touching it is a shocking experience."),
        ("insulate", "Insulate", "volt", "passive", 0, 100, {"resist": {"element": "stone"}}, 3, "endurance", ["static_field"], endurance(3), "storm_wings",
         "Grows storm-cloud wings that cushion falling rocks."),
        ("feather_flurry", "Feather Flurry", "neutral", "attack", 25, 95, {"multi": {"min": 2, "max": 5}}, 1, "mastery", [], mastery(1), None,
         "A blizzard of feathers."),
        ("night_vision", "Night Vision", "volt", "buff", 0, 100, {"crit": {"bonus": 30}}, 2, "mastery", ["feather_flurry"], mastery(2), None,
         "Owls see everything."),
        ("blink", "Blink", "volt", "passive", 0, 100, {"first_strike": {}}, 3, "mastery", ["night_vision"], mastery(3), None,
         "Moves at the speed of a context switch."),
        ("ball_lightning", "Ball Lightning", "volt", "attack", 135, 85, {"stun": {"chance": 30}}, 4, "capstone", ["thunderstorm", "insulate"], capstone(), "halo",
         "A crackling halo forms above its head."),
        ("race_condition", "Race Condition", "glitch", "attack", 40, 95, {"multi": {"min": 2, "max": 3}, "first_strike": {}}, 5, "secret", [], [[("openai", "output", 500 * K)]], "glitch_aura",
         "Secret: 500k output tokens on OpenAI/Codex models. Hits before it was even called."),
    ])),
)

GUSTAIL = Species(
    "gustail", "Gustail", "gale",
    "A ferret riding a cloud of its own tail. Gone before you hit enter.",
    {"hp": 75, "atk": 85, "def": 60, "spd": 100},
    {"primary": "#b8a6e8", "secondary": "#ffffff", "accent": "#6fd3c2", "eyes": "#241d3a"},
    tuple(_starter("gustail", "Gust", "gale", 50, "A rude little breeze.") + _tree("gustail", [
        ("air_slash", "Air Slash", "gale", "attack", 70, 95, {"crit": {"bonus": 15}}, 1, "power", [], power(1), None,
         "A blade of compressed air."),
        ("tailwind", "Tailwind", "gale", "buff", 0, 100, {"stat": {"stat": "spd", "stages": 2, "target": "self", "turns": 4}}, 2, "power", ["air_slash"], power(2), "cloud_tail",
         "Its tail puffs into a full storm cloud."),
        ("hurricane", "Hurricane", "gale", "attack", 115, 80, {"stun": {"chance": 20}}, 3, "power", ["tailwind"], power(3), None,
         "Spins until the whole map is weather."),
        ("featherlight", "Featherlight", "gale", "buff", 0, 100, {"dodge": {"turns": 2}}, 1, "endurance", [], endurance(1), None,
         "Hard to hit a breeze."),
        ("fresh_air", "Fresh Air", "gale", "heal", 0, 100, {"heal": {"pct": 30}}, 2, "endurance", ["featherlight"], endurance(2), None,
         "A deep, restorative breath."),
        ("eye_of_storm", "Eye of the Storm", "gale", "passive", 0, 100, {"resist": {"element": "volt"}}, 3, "endurance", ["fresh_air"], endurance(3), "storm_wings",
         "Calm at the center. Grows wispy wings."),
        ("dust_devil", "Dust Devil", "gale", "attack", 45, 100, {"stat": {"stat": "atk", "stages": -1, "target": "foe", "turns": 3}}, 1, "mastery", [], mastery(1), None,
         "Sand in the eyes. Rude, but effective."),
        ("zephyr_strikes", "Zephyr Strikes", "gale", "attack", 30, 95, {"multi": {"min": 3, "max": 4}}, 2, "mastery", ["dust_devil"], mastery(2), None,
         "Four hits in the time it takes to blink."),
        ("slipstream", "Slipstream", "gale", "passive", 0, 100, {"first_strike": {}}, 3, "mastery", ["zephyr_strikes"], mastery(3), None,
         "Always first in the opening round."),
        ("sky_sovereign", "Sky Sovereign", "gale", "attack", 130, 90, {"stat": {"stat": "spd", "stages": -1, "target": "foe", "turns": 3}}, 4, "capstone", ["hurricane", "eye_of_storm"], capstone(), "sky_crown",
         "Rules the jet stream. Wears it as a crown."),
        ("twin_winds", "Twin Winds", "glitch", "attack", 45, 95, {"multi": {"min": 2, "max": 2}, "drain": {"ratio": 0.3}}, 5, "secret", [],
         [[("claude", "output", 200 * K), ("openai", "output", 200 * K)]], "glitch_aura",
         "Secret: 200k output tokens on BOTH Claude and OpenAI models. Two winds, one ferret."),
    ])),
)

SPECIES: dict[str, Species] = {s.id: s for s in (EMBERKIT, PEBBLOP, DRIZZLET, MOSSNAP, SPARKOWL, GUSTAIL)}

# ---- cosmetics -----------------------------------------------------------

# User-chosen accessories (customize). At most one per slot.
ACCESSORIES: dict[str, str] = {
    "tophat": "head", "beanie": "head", "wizard_hat": "head", "party_hat": "head",
    "bow": "head", "glasses": "face", "sunglasses": "face", "monocle": "face",
    "scarf": "neck", "bowtie": "neck", "bandana": "neck",
}

EYE_STYLES = ("round", "sleepy", "sparkle", "fierce")

# Mutations granted by skills (see Skill.mutation) plus battle badges.
MUTATIONS = sorted({s.mutation for sp in SPECIES.values() for s in sp.skills if s.mutation})
BADGES = {
    "champion_crown": "Won 3 challenges in a row.",
    "bandage": "Lost its last challenge. Wears it with pride.",
}

NAMED_COLORS = {
    "red": "#e04848", "orange": "#f08a24", "yellow": "#f5d02f", "gold": "#e0b030",
    "green": "#4caf50", "teal": "#2bb3a3", "cyan": "#38c8e8", "blue": "#3d7be0",
    "navy": "#24306e", "purple": "#8e5cd9", "violet": "#b07ce8", "pink": "#f27eb2",
    "magenta": "#d63fa8", "brown": "#8b5a2b", "tan": "#d2b48c", "white": "#f4f4f4",
    "silver": "#b8bec7", "gray": "#808890", "grey": "#808890", "black": "#202020",
    "mint": "#9de8c4", "lavender": "#c9b6f2", "peach": "#ffc4a3", "crimson": "#b3122e",
}


def stats_for(base: dict, level: int, form: int = 0) -> dict:
    """Battle stats: base x level growth x form; HP additionally x2.5."""
    mult = (1 + 0.04 * (level - 1)) * (1 + 0.02 * form)
    return {k: round(v * mult * (2.5 if k == "hp" else 1)) for k, v in base.items()}


def all_skills() -> dict[str, Skill]:
    return {s.id: s for sp in SPECIES.values() for s in sp.skills}
