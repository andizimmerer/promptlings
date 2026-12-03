"""Creature state (``state.json`` in ``paths.home()``) and everything derived from it.

Every function that changes the creature (``hatch``, ``customize``,
``refresh_unlocks``, ``set_loadout``, ``apply_battle_result``) also persists it.
Derived values (level, stats, appearance, snapshot) are computed from the
state plus the usage ledger and are never stored.

Only usage from ``window_start(st)`` onward counts: the hatch date minus a
14-day "nest egg".
"""

from __future__ import annotations

import getpass
import hashlib
import json
import os
import random
import re
import secrets
from datetime import date, timedelta
from pathlib import Path
from typing import Optional, Sequence

from promptlings import content, describe, usage
from promptlings.content import Skill, Species
from promptlings.paths import home

STATE_VERSION = 1
NEST_EGG_DAYS = 14
FORM_MIN, FORM_MAX = -5, 10
MAX_LOADOUT = 4
MAX_LEVEL = 50
ACTIVE_KINDS = ("attack", "buff", "heal")
DEFAULT_EYES = "round"
STREAK_FOR_CROWN = 3
MAX_NAME_LEN = 24
_PALETTE_KEYS = ("primary", "secondary", "accent", "eyes")
_HEX = re.compile(r"^#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


# ---- persistence ---------------------------------------------------------


def state_path() -> Path:
    return home() / "state.json"


def load() -> Optional[dict]:
    """The hatched creature, or None if nothing has hatched yet."""
    try:
        st = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return st if isinstance(st, dict) and st.get("species") in content.SPECIES else None


def save(st: dict) -> None:
    usage.write_json_atomic(state_path(), st)


def default_handle() -> str:
    try:
        return os.environ.get("USER") or getpass.getuser()
    except Exception:
        return "trainer"


def _clean_name(name: str) -> str:
    name = " ".join(str(name).split())
    if not name or len(name) > MAX_NAME_LEN or not name.isprintable():
        raise ValueError(f"name must be 1-{MAX_NAME_LEN} printable characters")
    return name


def hatch(species_id: str, name: str, handle: Optional[str] = None) -> dict:
    """Create (and save) a fresh creature, replacing any existing one."""
    if species_id not in content.SPECIES:
        raise ValueError(f"unknown species {species_id!r}; choose from {', '.join(content.SPECIES)}")
    sp = content.SPECIES[species_id]
    st = {
        "version": STATE_VERSION, "species": species_id, "name": _clean_name(name),
        "handle": handle or default_handle(), "hatched": date.today().isoformat(),
        "colors": {}, "eyes": DEFAULT_EYES, "accessories": [],
        "unlocked": [s.id for s in sp.skills if _is_starter(s)],
        "loadout": None, "form": 0,
        "record": {"wins": 0, "losses": 0, "streak": 0},
        "badges": [], "applied_battles": [],
        "sealed": False,  # the look can be changed until onboarding seals it
    }
    save(st)
    return st


def is_sealed(st: dict) -> bool:
    return bool(st.get("sealed", True))


def seal(st: dict) -> None:
    """Finish onboarding: from now on the creature looks the way it looks."""
    st["sealed"] = True
    save(st)


def reset() -> bool:
    """Release the creature. Token history (the ledger) and arena settings are kept."""
    path = state_path()
    if not path.exists():
        return False
    path.unlink()
    return True


def species_of(st: dict) -> Species:
    return content.SPECIES[st["species"]]


def window_start(st: dict) -> date:
    """First day whose usage counts: hatch date minus the nest egg."""
    return date.fromisoformat(st["hatched"]) - timedelta(days=NEST_EGG_DAYS)


# ---- customization -------------------------------------------------------


def parse_color(value: str) -> str:
    """Normalize a hex code or ``content.NAMED_COLORS`` name to ``#rrggbb``."""
    v = value.strip().lower()
    if v in content.NAMED_COLORS:
        return content.NAMED_COLORS[v]
    m = _HEX.match(v)
    if not m:
        raise ValueError(f"bad color {value!r}: use #rrggbb or one of {', '.join(sorted(content.NAMED_COLORS))}")
    h = m.group(1)
    return "#" + (h if len(h) == 6 else "".join(c * 2 for c in h))


def customize(st: dict, name: Optional[str] = None, primary: Optional[str] = None,
              secondary: Optional[str] = None, accent: Optional[str] = None,
              eyes_color: Optional[str] = None, eyes: Optional[str] = None,
              add: Sequence[str] = (), remove: Sequence[str] = (), reset: bool = False,
              description: Optional[str] = None, paint: Optional[dict] = None,
              clear_paint: bool = False) -> dict:
    """Apply cosmetic changes (all validated before anything changes) and save.

    Only allowed during onboarding; afterwards the look is final (``reset`` starts over).

    ``paint`` maps ``"x,y"`` to ``"#rrggbb"`` (or None to erase) on the sprite canvas.
    """
    if is_sealed(st):
        raise ValueError(f"{st['name']}'s look is final. `promptlings reset` releases it and starts over")
    apply_customization(st, name=name, primary=primary, secondary=secondary, accent=accent,
                        eyes_color=eyes_color, eyes=eyes, add=add, remove=remove, reset=reset,
                        description=description, paint=paint, clear_paint=clear_paint)
    save(st)
    return st


def apply_customization(st: dict, name: Optional[str] = None, primary: Optional[str] = None,
                        secondary: Optional[str] = None, accent: Optional[str] = None,
                        eyes_color: Optional[str] = None, eyes: Optional[str] = None,
                        add: Sequence[str] = (), remove: Sequence[str] = (), reset: bool = False,
                        description: Optional[str] = None, paint: Optional[dict] = None,
                        clear_paint: bool = False) -> dict:
    """``customize`` without the seal check and without saving (used for previews)."""
    colors = {k: parse_color(v) for k, v in
              zip(_PALETTE_KEYS, (primary, secondary, accent, eyes_color)) if v}
    if eyes is not None and eyes not in content.EYE_STYLES:
        raise ValueError(f"unknown eye style {eyes!r}; choose from {', '.join(content.EYE_STYLES)}")
    for acc in [*add, *remove]:
        if acc not in content.ACCESSORIES:
            raise ValueError(f"unknown accessory {acc!r}; choose from {', '.join(content.ACCESSORIES)}")
    new_name = _clean_name(name) if name is not None else None
    merged = {} if (reset or clear_paint) else dict(st.get("paint", {}))
    merged.update(paint or {})
    if len(merged) > describe.MAX_PAINT:
        raise ValueError(f"too much paint ({len(merged)} pixels); the limit is {describe.MAX_PAINT} "
                         "so your creature stays recognizable")

    if reset:
        st.update(colors={}, eyes=DEFAULT_EYES, accessories=[], description="")
    if description is not None:
        st["description"] = " ".join(description.split())[:describe.MAX_DESCRIPTION]
    st["paint"] = merged
    if new_name:
        st["name"] = new_name
    st["colors"].update(colors)
    if eyes is not None:
        st["eyes"] = eyes
    worn = [a for a in st["accessories"] if a not in remove]
    for acc in add:
        slot = content.ACCESSORIES[acc]
        worn = [a for a in worn if content.ACCESSORIES[a] != slot] + [acc]
    st["accessories"] = worn
    return st


# ---- skills and unlocks --------------------------------------------------


def _is_starter(skill: Skill) -> bool:
    return not skill.requires and not skill.prereqs


def unlocked_skills(st: dict) -> list[Skill]:
    have = set(st["unlocked"])
    return [s for s in species_of(st).skills if s.id in have]


class _Metrics:
    """Memoized ``usage.metric_for_family`` over the creature's counting window."""

    def __init__(self, st: dict, ledger: dict) -> None:
        self.ledger, self.since, self.cache = ledger, window_start(st), {}

    def get(self, family: str, metric: str) -> int:
        key = (family, metric)
        if key not in self.cache:
            self.cache[key] = usage.metric_for_family(self.ledger, family, metric, self.since)
        return self.cache[key]


def _cond_progress(metrics: _Metrics, cond: Sequence) -> dict:
    family, metric, need = cond
    have = metrics.get(family, metric)
    return {"family": family, "metric": metric, "have": have, "need": need,
            "pct": min(100, int(100 * have / need)) if need else 100}


def _best_alternative(metrics: _Metrics, skill: Skill) -> tuple[list[dict], int]:
    """Closest alternative (highest minimum condition pct) and that pct."""
    best: list[dict] = []
    best_pct = 100 if not skill.requires else -1
    for alt in skill.requires:
        conds = [_cond_progress(metrics, c) for c in alt]
        pct = min((c["pct"] for c in conds), default=100)
        if pct > best_pct:
            best, best_pct = conds, pct
    return best, best_pct


def progress(st: dict, ledger: dict) -> list[dict]:
    """Progress towards every skill of the species, in tree order."""
    metrics = _Metrics(st, ledger)
    unlocked = set(st["unlocked"])
    out = []
    for s in species_of(st).skills:
        best, pct = _best_alternative(metrics, s)
        out.append({
            "id": s.id, "name": s.name, "element": s.element, "kind": s.kind,
            "tier": s.tier, "branch": s.branch, "mutation": s.mutation,
            "secret": s.branch == "secret", "unlocked": s.id in unlocked,
            "prereqs": list(s.prereqs),
            "prereqs_met": all(p in unlocked for p in s.prereqs),
            "pct": 100 if s.id in unlocked else pct,
            "ready": s.id not in unlocked and all(p in unlocked for p in s.prereqs)
                     and (_is_starter(s) or pct >= 100),
            "best": best, "alternatives": len(s.requires),
        })
    return out


def _requirement_met(metrics: _Metrics, skill: Skill) -> bool:
    return _is_starter(skill) or _best_alternative(metrics, skill)[1] >= 100


def ready_skills(st: dict, ledger: dict) -> list[Skill]:
    """Skills the creature has earned but not learned yet: the user picks which to learn.

    Earning is automatic (token goals, including the nest egg); learning is the
    user's choice, one skill at a time. A skill becomes ready once its token
    goal is met and its prerequisites are learned.
    """
    metrics = _Metrics(st, ledger)
    have = set(st["unlocked"])
    return [s for s in species_of(st).skills
            if s.id not in have and all(p in have for p in s.prereqs) and _requirement_met(metrics, s)]


def refresh_unlocks(st: dict, ledger: dict, channel: str = "agent") -> list[str]:
    """Skills that became ready to learn since this ``channel`` last asked; saves.

    Each channel (``agent`` = Claude Code / Codex hooks, ``gui``, ``cli``) gets
    every new upgrade once, so seeing it in the app doesn't swallow the chat
    notification. Nothing is learned here: see :func:`learn`.
    """
    seen_all = st.get("ready_seen")
    if not isinstance(seen_all, dict):
        seen_all = {}
    seen = set(seen_all.get(channel, []))
    new = [s.id for s in ready_skills(st, ledger) if s.id not in seen]
    if new:
        seen_all[channel] = sorted(seen | set(new))
        st["ready_seen"] = seen_all
        save(st)
    return new


def find_skill(st: dict, query: str) -> Optional[Skill]:
    """A species skill by id, short id or (start of its) name, case-insensitive."""
    q = query.strip().lower().replace(" ", "_")
    skills = species_of(st).skills
    for s in skills:
        if q in (s.id.lower(), s.id.split(".")[-1].lower(), s.name.lower().replace(" ", "_")):
            return s
    starts = [s for s in skills if s.name.lower().replace(" ", "_").startswith(q)]
    return starts[0] if len(starts) == 1 else None


def learn(st: dict, ledger: dict, query: str) -> Skill:
    """Learn one ready skill (the user's choice); saves. Raises ValueError otherwise."""
    skill = find_skill(st, query)
    if skill is None:
        raise ValueError(f"no skill called {query!r}")
    if skill.id in st["unlocked"]:
        raise ValueError(f"{skill.name} is already learned")
    if skill not in ready_skills(st, ledger):
        missing = [p for p in skill.prereqs if p not in st["unlocked"]]
        if missing:
            names = " and ".join(species_of(st).skill(p).name for p in missing)
            raise ValueError(f"{skill.name} needs {names} first")
        raise ValueError(f"{skill.name} isn't earned yet: its token goal isn't met")
    st["unlocked"] = list(st["unlocked"]) + [skill.id]
    chosen = st.get("loadout") or []
    if chosen and skill.kind in ACTIVE_KINDS and len(chosen) < MAX_LOADOUT:
        st["loadout"] = list(chosen) + [skill.id]  # a hand-picked loadout with a free slot takes it
    save(st)
    return skill


def next_unlock(st: dict, ledger: dict) -> Optional[dict]:
    """The locked, non-secret skill with met prereqs that is closest to being earned (not yet ready)."""
    candidates = [p for p in progress(st, ledger)
                  if not p["unlocked"] and not p["ready"] and p["prereqs_met"] and not p["secret"]]
    return max(candidates, key=lambda p: (p["pct"], -p["tier"]), default=None)


# ---- level and stats -----------------------------------------------------


def xp(st: dict, ledger: dict) -> int:
    t = usage.totals(ledger, window_start(st))
    return sum(m["output"] + m["input"] // 50 for m in t.values())


def level_for_xp(points: int) -> int:
    return min(MAX_LEVEL, 1 + int((points / 5000) ** 0.4))


def xp_for_level(lvl: int) -> int:
    """Minimum XP needed to reach ``lvl``."""
    n = 0 if lvl <= 1 else int(5000 * (lvl - 1) ** 2.5)
    while level_for_xp(n) < lvl:  # guard against float rounding
        n += 1
    return n


def level(st: dict, ledger: dict) -> int:
    return level_for_xp(xp(st, ledger))


def stats(st: dict, ledger: dict) -> dict:
    return content.stats_for(species_of(st).base, level(st, ledger), st.get("form", 0))


# ---- appearance ----------------------------------------------------------


def mutations(st: dict) -> list[str]:
    out: list[str] = []
    for s in unlocked_skills(st):
        if s.mutation and s.mutation not in out:
            out.append(s.mutation)
    return out


def appearance(st: dict) -> dict:
    sp = species_of(st)
    return {
        "species": sp.id,
        "palette": {**sp.palette, **st.get("colors", {})},
        "eyes": st.get("eyes", DEFAULT_EYES),
        "accessories": list(st.get("accessories", [])),
        "mutations": mutations(st),
        "badges": list(st.get("badges", [])),
        "description": st.get("description", ""),
        "paint": dict(st.get("paint", {})),
    }


# ---- loadout -------------------------------------------------------------


def _strength(s: Skill) -> tuple:
    return (s.power * s.accuracy, s.tier)


def default_loadout(st: dict) -> list[str]:
    """Strongest attacks plus the best support move (if any), up to four."""
    actives = [s for s in unlocked_skills(st) if s.kind in ACTIVE_KINDS]
    attacks = sorted((s for s in actives if s.kind == "attack"), key=_strength, reverse=True)
    support = sorted((s for s in actives if s.kind != "attack"), key=lambda s: s.tier, reverse=True)
    picked = attacks[:MAX_LOADOUT - 1] + support[:1] if support else attacks[:MAX_LOADOUT]
    rest = [s for s in attacks + support if s not in picked]
    return [s.id for s in (picked + rest)[:MAX_LOADOUT]]


def loadout(st: dict) -> list[Skill]:
    """The chosen loadout if still valid, else the default one."""
    chosen = st.get("loadout") or []
    valid = {s.id: s for s in unlocked_skills(st) if s.kind in ACTIVE_KINDS}
    if chosen and all(i in valid for i in chosen):
        return [valid[i] for i in chosen]
    return [valid[i] for i in default_loadout(st)]


def set_loadout(st: dict, ids: Sequence[str]) -> dict:
    """Set the battle loadout (empty = back to default) and save.

    Ids may be full (``emberkit.fire_breath``) or short (``fire_breath``).
    """
    sp = species_of(st)
    valid = {s.id for s in unlocked_skills(st) if s.kind in ACTIVE_KINDS}
    full = [i if "." in i else f"{sp.id}.{i}" for i in ids]
    if len(full) > MAX_LOADOUT:
        raise ValueError(f"a loadout holds at most {MAX_LOADOUT} skills")
    if len(set(full)) != len(full):
        raise ValueError("duplicate skill in loadout")
    bad = [i for i in full if i not in valid]
    if bad:
        raise ValueError(f"not an unlocked active skill: {', '.join(bad)}")
    st["loadout"] = full or None
    save(st)
    return st


# ---- battle --------------------------------------------------------------


def snapshot(st: dict, ledger: dict) -> dict:
    """Battle snapshot as specified in docs/CONTRACTS.md."""
    sp = species_of(st)
    return {
        "trainer": st["handle"], "name": st["name"], "species": sp.id,
        "element": sp.element, "level": level(st, ledger), "form": st.get("form", 0),
        "stats": stats(st, ledger),
        "skills": [s.battle_dict() for s in loadout(st)],
        "passives": [s.battle_dict() for s in unlocked_skills(st) if s.kind == "passive"],
        "appearance": appearance(st), "content_version": content.CONTENT_VERSION,
    }


def _set_badge(st: dict, badge: str, on: bool) -> None:
    badges = [b for b in st.get("badges", []) if b != badge]
    st["badges"] = badges + [badge] if on else badges


def apply_battle_result(st: dict, battle_id: str, won: bool) -> bool:
    """Apply a ranked battle outcome once; returns False if already applied."""
    applied = st.setdefault("applied_battles", [])
    if battle_id in applied:
        return False
    applied.append(battle_id)
    rec = st.setdefault("record", {"wins": 0, "losses": 0, "streak": 0})
    if won:
        rec["wins"] += 1
        rec["streak"] += 1
    else:
        rec["losses"] += 1
        rec["streak"] = 0
    st["form"] = max(FORM_MIN, min(FORM_MAX, st.get("form", 0) + (1 if won else -1)))
    _set_badge(st, "bandage", not won)
    _set_badge(st, "champion_crown", rec["streak"] >= STREAK_FOR_CROWN)
    save(st)
    return True


def level_band(lvl: int, width: int = 5) -> str:
    lo = (lvl // width) * width
    return f"{max(1, lo)}-{lo + width - 1}"


def _rumor_factor(st: dict) -> float:
    """A 0.8-1.2 fudge factor that changes daily, so repeated syncs can't be averaged.

    Seeded by a private per-creature secret, so coworkers can't recompute it.
    """
    if "rumor_secret" not in st:
        st["rumor_secret"] = secrets.token_hex(16)
        save(st)
    secret = st["rumor_secret"]
    seed = hashlib.sha256(f"{secret}:{date.today().isoformat()}".encode()).hexdigest()
    return random.Random(seed).uniform(0.8, 1.2)


def public_card(st: dict, ledger: dict) -> dict:
    """Fuzzy arena card: enough to tempt a challenger, never exact stats or skills."""
    sp = species_of(st)
    rumor = sum(stats(st, ledger).values()) * _rumor_factor(st)
    rec = st.get("record", {})
    return {
        "trainer": st["handle"], "name": st["name"], "species": sp.id,
        "species_name": sp.name, "element": sp.element,
        "appearance": appearance(st), "level_band": level_band(level(st, ledger)),
        "record": {"wins": rec.get("wins", 0), "losses": rec.get("losses", 0),
                   "streak": rec.get("streak", 0)},
        "skill_count": len(st["unlocked"]),
        "power_rumor": int(round(rumor / 10.0)) * 10,
    }
