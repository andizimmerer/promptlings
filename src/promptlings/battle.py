"""Deterministic turn-based battle engine.

``simulate(a, b, seed)`` is pure: the outcome depends only on the two
snapshots and the seed. Mechanics draw from ``random.Random(sha256(seed))``;
commentary wording draws from a second generator derived from the same seed,
so rewording a template never changes who wins.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass, field
from typing import Optional

from promptlings import content, elements

MAX_ROUNDS = 20
MAX_LEVEL = 50
FORM_RANGE = (-5, 10)
LOADOUT_SIZE = 4

DAMAGE_SCALE = 0.36
DAMAGE_ROLL = (0.7, 1.15)  # wide on purpose: underdogs should have a real chance
STAB = 1.2
BASE_CRIT = 10
CRIT_MULT = 1.6
STAGE_STEP = 0.25
MAX_STAGE = 4
BURN_PCT = 4
SOAK_SPEED = 0.7
ROOT_SKIP = 35
DODGE_EVADE = 50
RALLY_HP = 0.35  # once per battle, a creature knocked below this may rally
RALLY_CHANCE = 40
AI_TEMPERATURE = 0.15  # softmax temperature, relative to the best move's score

# Level at which each skill tier is typically unlocked by an active user
# (derived from the tier thresholds in content.py and the level curve).
TIER_LEVEL = {1: 4, 2: 8, 3: 14, 4: 25, 5: 10}

STAT_LABEL = {"atk": "attack", "def": "defense", "spd": "speed"}


# ---- snapshot helpers ----------------------------------------------------


def growth(level: int) -> float:
    return 1 + 0.04 * (level - 1)


def stats_for(species_id: str, level: int, form: int = 0) -> dict:
    """Battle stats per CONTRACTS: base x level growth x form, HP also x2.5."""
    return content.stats_for(content.SPECIES[species_id].base, level, form)


def snapshot_digest(snapshot: dict, salt: str) -> str:
    canonical = json.dumps(snapshot, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256((canonical + salt).encode("utf-8")).hexdigest()


def validate_snapshot(snap: object) -> list[str]:
    """Problems that make a (coworker-supplied) snapshot unfit to battle."""
    if not isinstance(snap, dict):
        return ["snapshot is not an object"]
    problems = []
    sp = content.SPECIES.get(snap.get("species"))
    level, form = snap.get("level"), snap.get("form")
    if sp is None:
        return [f"unknown species {snap.get('species')!r}"]
    if snap.get("element") != sp.element:
        problems.append("element does not match species")
    if not isinstance(level, int) or not 1 <= level <= MAX_LEVEL:
        return problems + ["level out of range"]
    if not isinstance(form, int) or not FORM_RANGE[0] <= form <= FORM_RANGE[1]:
        return problems + ["form out of range"]
    stats = snap.get("stats")
    expected = stats_for(sp.id, level, form)
    if not isinstance(stats, dict) or any(
        not isinstance(stats.get(k), int) or abs(stats[k] - v) > 0.03 * v + 2
        for k, v in expected.items()
    ):
        problems.append("stats do not match species/level/form")
    skills, passives = snap.get("skills"), snap.get("passives")
    if not isinstance(skills, list) or not 1 <= len(skills) <= LOADOUT_SIZE:
        return problems + ["loadout must hold 1-4 skills"]
    if not isinstance(passives, list):
        return problems + ["passives must be a list"]
    known = {s.id: s for s in sp.skills}
    same_version = snap.get("content_version") == content.CONTENT_VERSION
    for entry, want_passive in [(s, False) for s in skills] + [(p, True) for p in passives]:
        sk = known.get(entry.get("id")) if isinstance(entry, dict) else None
        if sk is None or (sk.kind == "passive") != want_passive:
            problems.append(f"skill {entry.get('id') if isinstance(entry, dict) else entry!r} not valid here")
        elif same_version and entry != sk.battle_dict():
            problems.append(f"skill {sk.id} was modified")
    if not isinstance(snap.get("name"), str):
        problems.append("missing name")
    return problems


def _unlockable(sp: content.Species, level: int, rng: random.Random) -> list[content.Skill]:
    """A plausible unlocked set: random progress along each branch, capped by level."""
    unlocked = [s for s in sp.skills if s.tier == 0]
    by_branch: dict[str, list[content.Skill]] = {}
    for s in sp.skills:
        if 1 <= s.tier <= 3:
            by_branch.setdefault(s.branch, []).append(s)
    max_tier = max([0] + [t for t in (1, 2, 3) if level >= TIER_LEVEL[t]])
    for nodes in by_branch.values():
        depth = rng.randint(max(0, max_tier - 1), max_tier) if max_tier else 0
        unlocked += sorted(nodes, key=lambda s: s.tier)[:depth]
    have = {s.id for s in unlocked}
    for s in sp.skills:
        if s.tier == 4 and level >= TIER_LEVEL[4] and set(s.prereqs) <= have and rng.random() < 0.7:
            unlocked.append(s)
        elif s.tier == 5 and level >= TIER_LEVEL[5] and rng.random() < 0.1:
            unlocked.append(s)
    return unlocked


def wild_opponent(level: int, seed: str) -> dict:
    """A wild creature snapshot of the given level with a plausible loadout."""
    rng = random.Random(int(hashlib.sha256(f"wild:{seed}".encode()).hexdigest(), 16))
    level = max(1, min(MAX_LEVEL, level))
    sp = rng.choice(sorted(content.SPECIES.values(), key=lambda s: s.id))
    unlocked = _unlockable(sp, level, rng)
    actives = [s for s in unlocked if s.kind != "passive"]
    attacks = sorted((s for s in actives if s.kind == "attack"), key=lambda s: (-s.power, s.id))
    loadout = [attacks[0]]
    rest = [s for s in actives if s is not attacks[0]]
    loadout += rng.sample(rest, min(LOADOUT_SIZE - 1, len(rest)))
    return {
        "trainer": "wild", "name": f"Wild {sp.name}", "species": sp.id,
        "element": sp.element, "level": level, "form": 0,
        "stats": stats_for(sp.id, level),
        "skills": [s.battle_dict() for s in loadout],
        "passives": [s.battle_dict() for s in unlocked if s.kind == "passive"],
        "appearance": {
            "species": sp.id, "palette": dict(sp.palette), "eyes": "round",
            "accessories": [], "badges": [],
            "mutations": sorted({s.mutation for s in unlocked if s.mutation}),
        },
        "content_version": content.CONTENT_VERSION,
    }


# ---- fighters ------------------------------------------------------------


@dataclass
class _Fighter:
    side: str
    name: str
    element: str
    level: int
    max_hp: int
    atk: int
    df: int
    spd: int
    skills: list
    hp: int = 0
    shield: int = 0
    stages: dict = field(default_factory=dict)  # stat -> [stages, turns]
    statuses: dict = field(default_factory=dict)  # burn/soak/root/dodge/focus -> turns
    focus_bonus: int = 0
    stunned: bool = False
    stun_immune: bool = False
    thorns: int = 0
    regen: int = 0
    resist: dict = field(default_factory=dict)  # element -> passive name
    sturdy: bool = False
    first_strike: bool = False
    rallied: bool = False

    @classmethod
    def from_snapshot(cls, side: str, snap: dict) -> "_Fighter":
        st = snap["stats"]
        f = cls(side=side, name=snap["name"], element=snap["element"], level=snap["level"],
                max_hp=st["hp"], atk=st["atk"], df=st["def"], spd=st["spd"],
                skills=list(snap["skills"]), hp=st["hp"])
        for p in snap.get("passives", []):
            eff = p.get("effect") or {}
            f.thorns += eff.get("thorns", {}).get("pct", 0)
            f.regen += eff.get("regen", {}).get("pct", 0)
            if "resist" in eff:
                f.resist[eff["resist"]["element"]] = p["name"]
            f.sturdy = f.sturdy or "sturdy" in eff
            f.first_strike = f.first_strike or "first_strike" in eff
        return f

    def stage_mult(self, stat: str) -> float:
        n = self.stages.get(stat, [0, 0])[0]
        return 1 + STAGE_STEP * n if n >= 0 else 1 / (1 + STAGE_STEP * -n)

    def eff_stat(self, stat: str) -> float:
        val = {"atk": self.atk, "def": self.df, "spd": self.spd}[stat] * self.stage_mult(stat)
        if stat == "spd" and "soak" in self.statuses:
            val *= SOAK_SPEED
        return val

    @property
    def alive(self) -> bool:
        return self.hp > 0

    @property
    def hp_frac(self) -> float:
        return self.hp / self.max_hp


# ---- engine --------------------------------------------------------------


def _rng(seed: str, salt: str = "") -> random.Random:
    return random.Random(int(hashlib.sha256((seed + salt).encode("utf-8")).hexdigest(), 16))


def _fmt_mult(m: float) -> str:
    return f"×{m:g}"


class _Battle:
    def __init__(self, a: dict, b: dict, seed: str):
        self.seed = seed
        self.rng = _rng(seed)
        self.say = _rng(seed, ":commentary")
        self.f = {"a": _Fighter.from_snapshot("a", a), "b": _Fighter.from_snapshot("b", b)}
        self.species = {"a": content.SPECIES[a["species"]].name, "b": content.SPECIES[b["species"]].name}
        self.events: list[dict] = []
        self.round = 0
        self.loser: Optional[str] = None

    # -- event plumbing --

    def emit(self, type_: str, text: str, actor: Optional[str] = None, target: Optional[str] = None,
             skill: Optional[dict] = None, **kw) -> None:
        ev = {
            "round": self.round, "type": type_, "actor": actor, "target": target,
            "skill": skill["id"] if skill else None,
            "skill_name": skill["name"] if skill else None,
            "element": skill["element"] if skill else None,
            "kind": skill["kind"] if skill else None,
            "hit": kw.get("hit", False), "damage": kw.get("damage", 0), "heal": kw.get("heal", 0),
            "effectiveness": kw.get("effectiveness", 1.0), "crit": kw.get("crit", False),
            "status": kw.get("status"),
            "hp": {s: f.hp for s, f in self.f.items()},
            "shield": {s: f.shield for s, f in self.f.items()},
            "text": text,
        }
        self.events.append(ev)

    def pick(self, options: list[str], **kw) -> str:
        return self.say.choice(options).format(**kw)

    def foe(self, side: str) -> _Fighter:
        return self.f["b" if side == "a" else "a"]

    # -- damage model --

    def multiplier(self, att: _Fighter, dfn: _Fighter, skill: dict) -> tuple[float, float]:
        """(type effectiveness, total multiplier incl. STAB and resist)."""
        eff = elements.effectiveness(skill["element"], dfn.element)
        total = eff * (STAB if skill["element"] == att.element else 1.0)
        if skill["element"] in dfn.resist:
            total *= 0.5
        return eff, total

    def base_damage(self, att: _Fighter, dfn: _Fighter, skill: dict) -> float:
        raw = skill["power"] * att.eff_stat("atk") / dfn.eff_stat("def") * growth(att.level) * DAMAGE_SCALE
        return (raw + 2) * self.multiplier(att, dfn, skill)[1]

    def crit_chance(self, att: _Fighter, skill: dict) -> int:
        return BASE_CRIT + _eff(skill).get("crit", {}).get("bonus", 0) + att.focus_bonus

    def expected_damage(self, att: _Fighter, dfn: _Fighter, skill: dict) -> float:
        eff = _eff(skill)
        hits = (eff["multi"]["min"] + eff["multi"]["max"]) / 2 if "multi" in eff else 1
        crit = 1 + (CRIT_MULT - 1) * min(100, self.crit_chance(att, skill)) / 100
        evade = DODGE_EVADE / 100 if "dodge" in dfn.statuses else 0
        acc = skill["accuracy"] / 100 * (1 - evade)
        return self.base_damage(att, dfn, skill) * sum(DAMAGE_ROLL) / 2 * hits * crit * acc

    # -- AI --

    def score(self, me: _Fighter, foe: _Fighter, skill: dict) -> float:
        eff = _eff(skill)
        early = max(0.3, 1 - 0.15 * (self.round - 1))
        if skill["kind"] == "attack":
            exp = self.expected_damage(me, foe, skill)
            remaining = foe.hp + foe.shield
            val = min(exp, remaining) / foe.max_hp * 100
            if exp >= remaining:
                val += 25
            if "burn" in eff and "burn" not in foe.statuses and foe.element != "ember":
                val += eff["burn"]["chance"] / 100 * BURN_PCT * eff["burn"]["turns"] * 0.7
            if "soak" in eff and "soak" not in foe.statuses:
                val += eff["soak"]["chance"] / 100 * 6
            if "root" in eff and "root" not in foe.statuses:
                val += eff["root"]["chance"] / 100 * eff["root"]["turns"] * 4
            if "stun" in eff:
                val += eff["stun"]["chance"] / 100 * 12
            if "stat" in eff and not self._stat_active(me, foe, eff["stat"]):
                val += 6 * early
            if "drain" in eff:
                val += eff["drain"]["ratio"] * val * (1 - me.hp_frac)
            if "recoil" in eff:
                val -= eff["recoil"]["ratio"] * val * (1.5 - me.hp_frac)
            if "first_strike" in eff:
                val += 4
            return val
        if skill["kind"] == "heal":
            amount = min(eff.get("heal", {}).get("pct", 0) * me.max_hp / 100, me.max_hp - me.hp)
            return amount / me.max_hp * 100 * (1.6 if me.hp_frac < 0.4 else 0.7)
        val = 0.0  # buff
        if "stat" in eff and not self._stat_active(me, foe, eff["stat"]):
            val += 9 * abs(eff["stat"]["stages"]) * early * (0.5 + me.hp_frac)
        if "crit" in eff and "focus" not in me.statuses:
            val += eff["crit"]["bonus"] * 0.3 * early
        if "dodge" in eff and "dodge" not in me.statuses:
            val += 14 * early
        if "shield" in eff and me.shield == 0:
            val += eff["shield"]["pct"] * (1.0 if me.hp_frac < 0.6 else 0.6)
        if "heal" in eff:
            val += min(eff["heal"]["pct"], (1 - me.hp_frac) * 100)
        return val

    @staticmethod
    def _stat_active(me: _Fighter, foe: _Fighter, st: dict) -> bool:
        who = me if st.get("target", "self") == "self" else foe
        n = who.stages.get(st["stat"], [0, 0])[0]
        return n * st["stages"] > 0

    def choose(self, me: _Fighter, foe: _Fighter) -> dict:
        scores = [self.score(me, foe, s) for s in me.skills]
        top = max(scores)
        temp = max(1.0, AI_TEMPERATURE * top)
        weights = [math.exp((s - top) / temp) for s in scores]
        return self.rng.choices(me.skills, weights=weights)[0]

    # -- turn order --

    def order(self, moves: dict) -> list[str]:
        def key(side: str) -> tuple:
            f = self.f[side]
            prio = "first_strike" in _eff(moves[side])
            opener = self.round == 1 and f.first_strike
            return (prio, opener, f.eff_stat("spd"))

        ka, kb = key("a"), key("b")
        if ka == kb:
            return ["a", "b"] if self.rng.random() < 0.5 else ["b", "a"]
        return ["a", "b"] if ka > kb else ["b", "a"]

    # -- actions --

    def act(self, side: str, skill: dict) -> None:
        me, foe = self.f[side], self.foe(side)
        if me.stunned:
            me.stunned, me.stun_immune = False, True
            self.emit("status", self.pick([
                "{n} is stunned and can't move!", "{n} sees stars and skips its turn.",
                "{n} is still rattled — no move this turn.",
            ], n=me.name), target=side, status="stun")
            return
        me.stun_immune = False
        if "root" in me.statuses and self.rng.random() * 100 < ROOT_SKIP:
            self.emit("status", self.pick([
                "{n} struggles against the roots and can't attack!",
                "{n} is stuck fast — turn lost.",
            ], n=me.name), target=side, status="root")
            return
        if skill["kind"] == "attack":
            self.attack(me, foe, skill)
        else:
            self.support(me, foe, skill)

    def roast(self, me: _Fighter, foe: _Fighter, skill: dict, eff: float) -> str:
        if eff > 0.5:
            return ""
        best = max(elements.effectiveness(s["element"], foe.element)
                   for s in me.skills if s["kind"] == "attack")
        if best <= eff:
            return " " + self.pick([
                "{n} has literally nothing better against {el}. Bold strategy.",
                "Someone should have packed a non-{my} move for this one.",
                "{n}'s loadout was not built for {el}. It shows.",
                "Type chart? {n} has never heard of her.",
            ], n=me.name, el=foe.element, my=skill["element"])
        return " " + self.pick([
            "Questionable call, coach.", "The crowd groans — it had better options.",
            "Did it misclick?",
        ])

    def attack(self, me: _Fighter, foe: _Fighter, skill: dict) -> None:
        eff_d = _eff(skill)
        eff, _ = self.multiplier(me, foe, skill)
        roast = self.roast(me, foe, skill, eff)
        fmt = dict(n=me.name, t=foe.name, s=skill["name"])
        dodged = "dodge" in foe.statuses and self.rng.random() * 100 < DODGE_EVADE
        if dodged or self.rng.random() * 100 >= skill["accuracy"]:
            text = self.pick([
                "{t} slips away — {s} whiffs!", "{n}'s {s} hits nothing but air.",
                "{t} was never there. {s} misses.",
            ] if dodged else [
                "{n}'s {s} misses!", "{n} winds up {s}… and misses completely.",
                "{s} goes wide. {t} looks smug.",
            ], **fmt)
            self.emit("move", text + roast, me.side, foe.side, skill, effectiveness=eff)
            return
        hits = self.rng.randint(eff_d["multi"]["min"], eff_d["multi"]["max"]) if "multi" in eff_d else 1
        crit = self.rng.random() * 100 < self.crit_chance(me, skill)
        base = self.base_damage(me, foe, skill) * (CRIT_MULT if crit else 1)
        dealt = 0
        if eff > 0:
            dealt = sum(max(1, round(base * self.rng.uniform(*DAMAGE_ROLL))) for _ in range(hits))
        absorbed = min(foe.shield, dealt)
        foe.shield -= absorbed
        lost = min(foe.hp, dealt - absorbed)
        sturdy_saved = False
        if lost >= foe.hp and foe.sturdy and foe.hp > 1:
            lost, foe.sturdy, sturdy_saved = foe.hp - 1, False, True
        foe.hp -= lost
        heal = 0
        if "drain" in eff_d and dealt:
            heal = min(me.max_hp - me.hp, round(dealt * eff_d["drain"]["ratio"]))
            me.hp += heal
        applied, landed = self.apply_effects(me, foe, eff_d) if foe.alive else ([], [])
        rally = self.rally(foe) if foe.alive else None

        parts = [self.hit_line(me, foe, skill, eff, dealt, hits)]
        if crit:
            parts.append(self.pick(["Critical hit!", "A crit! Right on the weak spot.", "Crit!"]))
        if absorbed:
            parts.append(f"{foe.name}'s shield soaks up {absorbed}.")
        if sturdy_saved:
            parts.append(self.pick(["{t} hangs on with 1 HP — Sturdy!", "Sturdy! {t} refuses to fall."], **fmt))
        if heal:
            parts.append(f"{me.name} drains {heal} HP.")
        parts += applied
        if rally:
            parts.append(rally)
        self.emit("move", " ".join(parts) + roast, me.side, foe.side, skill, hit=True, damage=lost,
                  heal=heal, effectiveness=eff, crit=crit,
                  status=",".join(landed) or None)
        if self.check_faint(foe):
            return
        self.backlash(me, foe, eff_d, dealt)

    def hit_line(self, me: _Fighter, foe: _Fighter, skill: dict, eff: float, dealt: int, hits: int) -> str:
        fmt = dict(n=me.name, t=foe.name, s=skill["name"], d=dealt, h=hits, m=_fmt_mult(eff))
        if eff == 0:
            return self.pick(["{n}'s {s} does nothing at all to {t}."], **fmt)
        flavor = elements.MATCHUP_FLAVOR.get((skill["element"], foe.element))
        multi = f" ({hits} hits)" if hits > 1 else ""
        if flavor and eff != 1.0:
            line = f"{me.name}'s {skill['name']} {flavor}{'!' if eff > 1 else '…'} ({fmt['m']}) {dealt} damage{multi}."
        else:
            line = self.pick([
                "{n} uses {s} for {d} damage.", "{n}'s {s} lands — {d} damage.",
                "{s}! {t} takes {d}.", "{n} hits {t} with {s}: {d} damage.",
            ], **fmt) + multi
        desc = elements.describe(eff)
        if eff >= elements.SUPER:
            line += " " + self.pick(["It's super effective!", "Super effective — that one stung!",
                                     "The type chart smiles upon {n}."], **fmt)
        elif eff <= 0.25:
            line += " " + self.pick(["Hopeless.", "That's {desc}. Ouch, for {n}'s pride.",
                                     "{t} barely notices."], desc=desc, **fmt)
        elif eff < 1 and not flavor:
            line += f" It's {desc} ({fmt['m']})."
        elif 1 < eff < elements.SUPER:
            line += f" Reality flickers — {desc} ({fmt['m']})."
        return line

    def apply_effects(self, me: _Fighter, foe: _Fighter, eff: dict) -> tuple[list[str], list[str]]:
        """(commentary lines, effect keys that actually landed)."""
        out, landed = [], []
        if "burn" in eff and foe.element != "ember" and self.roll(eff["burn"]["chance"]):
            foe.statuses["burn"] = max(foe.statuses.get("burn", 0), eff["burn"]["turns"])
            out.append(self.pick(["{t} catches fire!", "{t} is burning!", "Smoke rises from {t}."], t=foe.name))
            landed.append("burn")
        if "soak" in eff and self.roll(eff["soak"]["chance"]):
            foe.statuses["soak"] = max(foe.statuses.get("soak", 0), eff["soak"]["turns"])
            out.append(self.pick(["{t} is soaked and slows down.", "{t} is dripping wet. Sluggish!"], t=foe.name))
            landed.append("soak")
        if "root" in eff and self.roll(eff["root"]["chance"]):
            foe.statuses["root"] = max(foe.statuses.get("root", 0), eff["root"]["turns"])
            out.append(self.pick(["{t} is rooted to the spot!", "{t} is tangled up!"], t=foe.name))
            landed.append("root")
        if "stun" in eff and not foe.stun_immune and self.roll(eff["stun"]["chance"]):
            foe.stunned = True
            out.append(self.pick(["{t} is stunned!", "{t} is seeing stars!"], t=foe.name))
            landed.append("stun")
        if "stat" in eff:
            out.append(self.apply_stat(me, foe, eff["stat"]))
            landed.append("stat")
        return out, landed

    def rally(self, f: _Fighter) -> Optional[str]:
        """Underdog rally: the first time a creature drops low it may surge back (+2 ATK, +1 SPD)."""
        if f.rallied or f.hp_frac >= RALLY_HP:
            return None
        f.rallied = True
        if not self.roll(RALLY_CHANCE):
            return None
        for stat, gain in (("atk", 2), ("spd", 1)):
            cur = f.stages.get(stat, [0, 0])
            f.stages[stat] = [min(MAX_STAGE, cur[0] + gain), max(cur[1], 3)]
        return self.pick([
            "{n} refuses to go down like this. UNDERDOG RALLY!",
            "{n} digs deep. Its eyes blaze. Rally!",
            "The crowd chants {n}'s name. It rallies!",
        ], n=f.name)

    def roll(self, chance: float) -> bool:
        return self.rng.random() * 100 < chance

    def apply_stat(self, me: _Fighter, foe: _Fighter, st: dict) -> str:
        who = me if st.get("target", "self") == "self" else foe
        cur = who.stages.get(st["stat"], [0, 0])
        stages = max(-MAX_STAGE, min(MAX_STAGE, cur[0] + st["stages"]))
        who.stages[st["stat"]] = [stages, max(cur[1], st.get("turns", 3))]
        label = STAT_LABEL[st["stat"]]
        if st["stages"] > 0:
            return f"{who.name}'s {label} rises{' sharply' if st['stages'] > 1 else ''}!"
        return f"{who.name}'s {label} drops{' harshly' if st['stages'] < -1 else ''}!"

    def support(self, me: _Fighter, foe: _Fighter, skill: dict) -> None:
        eff = _eff(skill)
        parts = [self.pick(["{n} uses {s}.", "{n} calls on {s}!", "{s}!"], n=me.name, s=skill["name"])]
        heal = 0
        if "heal" in eff:
            heal = min(me.max_hp - me.hp, round(me.max_hp * eff["heal"]["pct"] / 100))
            me.hp += heal
            parts.append(f"{me.name} recovers {heal} HP." if heal else f"{me.name} was already at full HP. Wasted!")
        if "stat" in eff:
            parts.append(self.apply_stat(me, foe, eff["stat"]))
        if "shield" in eff:
            me.shield = max(me.shield, round(me.max_hp * eff["shield"]["pct"] / 100))
            parts.append(f"A {me.shield}-point shield shimmers around {me.name}.")
        if "dodge" in eff:
            me.statuses["dodge"] = max(me.statuses.get("dodge", 0), eff["dodge"]["turns"])
            parts.append(f"{me.name} becomes hard to hit.")
        if "crit" in eff:
            me.focus_bonus = eff["crit"]["bonus"]
            me.statuses["focus"] = 3
            parts.append(f"{me.name} zeroes in on weak spots.")
        status = ",".join(k for k in ("heal", "stat", "shield", "dodge", "crit") if k in eff) or None
        self.emit("move", " ".join(parts), me.side, me.side, skill, hit=True, heal=heal, status=status)

    def backlash(self, me: _Fighter, foe: _Fighter, eff: dict, dealt: int) -> None:
        if "recoil" in eff and dealt:
            dmg = min(me.hp, max(1, round(dealt * eff["recoil"]["ratio"])))
            me.hp -= dmg
            self.emit("status", self.pick(["{n} is hurt by recoil ({d}).", "That cost {n} {d} HP in recoil."],
                                          n=me.name, d=dmg), target=me.side, damage=dmg, status="recoil")
            if self.check_faint(me):
                return
        if foe.thorns and dealt:
            dmg = min(me.hp, max(1, round(dealt * foe.thorns / 100)))
            me.hp -= dmg
            self.emit("status", self.pick(["{t}'s spikes bite back for {d}!", "Ouch — {n} takes {d} from {t}'s thorns."],
                                          n=me.name, t=foe.name, d=dmg), target=me.side, damage=dmg, status="thorns")
            self.check_faint(me)

    def check_faint(self, f: _Fighter) -> bool:
        if f.alive or self.loser:
            return not f.alive
        self.loser = f.side
        self.emit("faint", self.pick(["{n} faints!", "{n} is down for the count!", "{n} can't go on!"], n=f.name),
                  target=f.side, status="faint")
        return True

    def end_of_round(self) -> None:
        for side in ("a", "b"):
            f = self.f[side]
            if not f.alive or self.loser:
                continue
            if "burn" in f.statuses:
                dmg = min(f.hp, max(1, round(f.max_hp * BURN_PCT / 100)))
                f.hp -= dmg
                self.emit("status", self.pick(["{n} is hurt by its burn ({d}).", "The burn sears {n} for {d}."],
                                              n=f.name, d=dmg), target=side, damage=dmg, status="burn")
                if self.check_faint(f):
                    return
            if f.regen and f.hp < f.max_hp:
                heal = min(f.max_hp - f.hp, max(1, round(f.max_hp * f.regen / 100)))
                f.hp += heal
                self.emit("status", self.pick(["{n} regenerates {h} HP.", "{n} quietly recovers {h} HP."],
                                              n=f.name, h=heal), target=side, heal=heal, status="regen")
            for key in list(f.statuses):
                f.statuses[key] -= 1
                if f.statuses[key] <= 0:
                    del f.statuses[key]
                    if key == "focus":
                        f.focus_bonus = 0
            for stat in list(f.stages):
                f.stages[stat][1] -= 1
                if f.stages[stat][1] <= 0:
                    del f.stages[stat]
                    self.emit("status", f"{f.name}'s {STAT_LABEL[stat]} returns to normal.",
                              target=side, status="stat_end")

    # -- main loop --

    def intro(self) -> None:
        a, b = self.f["a"], self.f["b"]
        line = (f"{a.name} ({self.species['a']}, Lv {a.level}) vs "
                f"{b.name} ({self.species['b']}, Lv {b.level})!")
        ab = elements.effectiveness(a.element, b.element)
        ba = elements.effectiveness(b.element, a.element)
        if ab != ba:
            fav, und = (a, b) if ab > ba else (b, a)
            line += " " + self.pick([
                "The type chart favors {f} — {u} has work to do.",
                "{u} is walking into a bad matchup.",
                "{fe} vs {ue}: advantage {f}.",
            ], f=fav.name, u=und.name, fe=fav.element, ue=und.element)
        else:
            line += " " + self.pick(["An even matchup on paper.", "No type edge here — pure skill.",
                                     "Let's see who prompted harder."])
        self.emit("intro", line)

    def run(self) -> str:
        self.intro()
        while not self.loser and self.round < MAX_ROUNDS:
            self.round += 1
            moves = {s: self.choose(self.f[s], self.foe(s)) for s in ("a", "b")}
            for side in self.order(moves):
                if self.loser:
                    break
                self.act(side, moves[side])
            if not self.loser:
                self.end_of_round()
        if self.loser:
            winner = "b" if self.loser == "a" else "a"
            text = self.pick(["{w} wins!", "{w} takes it!", "Victory for {w}!", "{w} stands tall. GG."],
                             w=self.f[winner].name)
        else:
            fa, fb = self.f["a"].hp_frac, self.f["b"].hp_frac
            winner = ("a" if self.rng.random() < 0.5 else "b") if fa == fb else ("a" if fa > fb else "b")
            text = (f"Time! After {MAX_ROUNDS} rounds {self.f[winner].name} wins on remaining HP "
                    f"({round(max(fa, fb) * 100)}% vs {round(min(fa, fb) * 100)}%).")
        self.emit("end", text, actor=winner, status="winner")
        return winner


def _eff(skill: dict) -> dict:
    return skill.get("effect") or {}


def simulate(a: dict, b: dict, seed: str) -> dict:
    """Fight snapshot ``a`` against ``b``; see CONTRACTS.md for the result schema."""
    battle = _Battle(a, b, seed)
    winner = battle.run()
    return {"seed": seed, "winner": winner, "rounds": battle.round, "a": a, "b": b,
            "events": battle.events}
