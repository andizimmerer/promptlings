#!/usr/bin/env python3
"""Build the project website (``docs/index.html``) from the code.

    python3 scripts/build_site.py            # write docs/index.html
    python3 scripts/build_site.py --check    # exit 1 if docs/index.html is stale

Everything on the page (species, skill trees, type chart, thresholds, sprites,
battle statistics, the sample replay) is computed from ``src/promptlings`` and
``README.md``, so rebuilding keeps the site in sync. The output is
byte-for-byte deterministic: fixed seeds, no timestamps, ordered iteration.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import math
import random
import re
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from promptlings import arena, autosync, battle, content, describe, elements, models, sprites, state  # noqa: E402
from promptlings.render import element_color, replay  # noqa: E402

OUT = ROOT / "docs" / "index.html"
README = ROOT / "README.md"
REPO = "https://github.com/andizimmerer/promptlings"

# Battle-stat sample sizes (kept modest so the test suite stays fast).
STAT_LEVELS = (15, 50)
PER_PAIR = 80  # battles per ordered species pair per level
GAP_BASE = 30
GAP_LEVELS = tuple(range(20, 41, 2))
GAP_PER_PAIR = 6

# Heavy-user daily usage, as stated in content.py's docstring (checked in build()).
HEAVY_OUT, HEAVY_IN = 90_000, 9_000_000

ESC = html.escape
EL_ORDER = elements.ELEMENTS
SPECIES = list(content.SPECIES.values())


def esc(value: object) -> str:
    return ESC(str(value), quote=True)


# ---- small formatting helpers ---------------------------------------------


def fmt_tokens(n: int) -> str:
    for size, unit in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if n >= size:
            v = n / size
            return f"{v:g}{unit}" if v == int(v) else f"{v:.1f}{unit}"
    return str(n)


def pct(x: float, digits: int = 0) -> str:
    return f"{x * 100:.{digits}f}%"


def el_chip(el: str, text: Optional[str] = None) -> str:
    emoji = elements.ELEMENT_EMOJI.get(el, "")
    return f'<span class="chip" style="--el:{element_color(el)}">{emoji} {esc(text or el)}</span>'


def mult_label(m: float) -> str:
    return f"×{m:g}"


def diverging(value: float, strength: float) -> Tuple[str, bool]:
    """Background for a diverging cell: positive -> --pos, negative -> --neg.

    ``strength`` in 0..1. Returns (css, use_light_text)."""
    if value == 0 or strength <= 0:
        return "background:var(--mid)", False
    mix = round(18 + 72 * min(1.0, strength))
    var = "--pos" if value > 0 else "--neg"
    return f"background:color-mix(in oklab,var({var}) {mix}%,var(--mid))", mix > 55


# ---- pixel art ------------------------------------------------------------

SEQ = (0, 1, 0, 1, 0, 1, 0, 3)  # idle animation: bob x3, then a blink
SLOT = 0.38  # seconds per animation slot


def pixel_paths(grid: Sequence[Sequence[Optional[str]]]) -> str:
    """One <path> per colour; every horizontal run becomes a merged rectangle."""
    runs: Dict[str, List[str]] = {}
    for y, row in enumerate(grid):
        x = 0
        while x < len(row):
            col = row[x]
            if col is None:
                x += 1
                continue
            k = x
            while k + 1 < len(row) and row[k + 1] == col:
                k += 1
            w = k - x + 1
            runs.setdefault(col, []).append(f"M{x} {y}h{w}v1h-{w}z")
            x = k + 1
    return "".join(f'<path fill="{c}" d="{"".join(d)}"/>' for c, d in runs.items())


class Art:
    """Collects sprite <symbol>s once; the page references them with <use>."""

    def __init__(self) -> None:
        self.syms: Dict[str, str] = {}

    def sym(self, key: str, grid) -> str:
        if key not in self.syms:
            self.syms[key] = (f'<symbol id="s-{key}" viewBox="0 0 32 32" shape-rendering="crispEdges">'
                              f"{pixel_paths(grid)}</symbol>")
        return key

    def img(self, key: str, app: dict, label: str, cls: str = "") -> str:
        self.sym(key, sprites.compose(app))
        return (f'<svg class="px {cls}" viewBox="0 0 32 32" role="img" aria-label="{esc(label)}">'
                f'<use href="#s-{key}"/></svg>')

    def face(self, key: str, app: dict, label: str, cls: str = "") -> str:
        """Just the head (species head_box), for comparing eye styles."""
        x0, y0, x1, y1 = sprites.SPECIES_ART[app["species"]].head_box
        grid = [row[x0:x1 + 1] for row in sprites.compose(app)[y0:y1 + 1]]
        w, h = x1 - x0 + 1, y1 - y0 + 1
        if key not in self.syms:
            self.syms[key] = (f'<symbol id="s-{key}" viewBox="0 0 {w} {h}" shape-rendering="crispEdges">'
                              f"{pixel_paths(grid)}</symbol>")
        return (f'<svg class="px {cls}" viewBox="0 0 {w} {h}" role="img" aria-label="{esc(label)}">'
                f'<use href="#s-{key}"/></svg>')

    def animated(self, key: str, app: dict, label: str, delay: float, cls: str = "") -> str:
        frames = sprites.frames(app, 4)
        uses = "".join(
            f'<use class="fr fr{k}" href="#s-{self.sym(key if k == 0 else f"{key}-f{k}", frames[k])}"/>'
            for k in sorted(set(SEQ)))
        return (f'<svg class="px anim {cls}" style="--d:{-delay:g}s" viewBox="0 0 32 32" role="img" '
                f'aria-label="{esc(label)}">{uses}</svg>')

    def defs(self) -> str:
        return ('<svg class="defs" aria-hidden="true" focusable="false"><defs>'
                + "".join(self.syms.values()) + "</defs></svg>")


def anim_css() -> str:
    n = len(SEQ)
    out = []
    for k in sorted(set(SEQ)):
        steps = "".join(f"{i * 100 / n:g}%{{visibility:{'visible' if SEQ[i] == k else 'hidden'}}}" for i in range(n))
        last = "visible" if SEQ[0] == k else "hidden"
        out.append(f"@keyframes fr{k}{{{steps}100%{{visibility:{last}}}}}")
        out.append(f".anim .fr{k}{{animation:fr{k} {n * SLOT:.2f}s step-end infinite;animation-delay:var(--d,0s)}}")
    return "".join(out)


FONT = {  # 5x7 pixel font for the logo
    "P": ("11110", "10001", "10001", "11110", "10000", "10000", "10000"),
    "R": ("11110", "10001", "10001", "11110", "10100", "10010", "10001"),
    "O": ("01110", "10001", "10001", "10001", "10001", "10001", "01110"),
    "M": ("10001", "11011", "10101", "10101", "10001", "10001", "10001"),
    "T": ("11111", "00100", "00100", "00100", "00100", "00100", "00100"),
    "L": ("10000", "10000", "10000", "10000", "10000", "10000", "11111"),
    "I": ("111", "010", "010", "010", "010", "010", "111"),
    "N": ("10001", "11001", "10101", "10011", "10001", "10001", "10001"),
    "G": ("01110", "10001", "10000", "10111", "10001", "10001", "01111"),
    "S": ("01111", "10000", "10000", "01110", "00001", "00001", "11110"),
}


def logo_svg(word: str = "PROMPTLINGS") -> str:
    d, x = [], 0
    for ch in word:
        rows = FONT[ch]
        for y, row in enumerate(rows):
            i = 0
            while i < len(row):
                if row[i] != "1":
                    i += 1
                    continue
                k = i
                while k + 1 < len(row) and row[k + 1] == "1":
                    k += 1
                d.append(f"M{x + i} {y}h{k - i + 1}v1h-{k - i + 1}z")
                i = k + 1
        x += len(rows[0]) + 1
    w = x - 1
    path = "".join(d)
    return (f'<svg class="logo" viewBox="-0.5 -0.5 {w + 1.5} 8.5" aria-hidden="true" shape-rendering="crispEdges">'
            '<defs><linearGradient id="logo-g" x1="0" y1="0" x2="0" y2="1">'
            '<stop offset="0" stop-color="#ffe066"/><stop offset=".55" stop-color="#ff8a3d"/>'
            '<stop offset="1" stop-color="#e0457b"/></linearGradient></defs>'
            f'<path transform="translate(.6 .6)" fill="var(--shadow)" d="{path}"/>'
            f'<path fill="url(#logo-g)" d="{path}"/></svg>')


# ---- README extraction (so the site mirrors it) ---------------------------


class Readme:
    def __init__(self, text: str) -> None:
        self.text = text

    def code_after(self, heading: str) -> str:
        i = self.text.index(heading)
        m = re.compile(r"```[a-z]*\n(.*?)```", re.S).search(self.text, i)
        if not m:
            raise SystemExit(f"README: no code block after {heading!r}")
        return m.group(1).strip()

    def find(self, pattern: str, flags: int = 0) -> str:
        m = re.search(pattern, self.text, flags)
        if not m:
            raise SystemExit(f"README: pattern {pattern!r} not found; update scripts/build_site.py")
        return m.group(1)

    def slash_commands(self) -> List[str]:
        seen: List[str] = []
        for c in re.findall(r"`(/promptlings:[\w-]+)`", self.text):
            if c not in seen:
                seen.append(c)
        return seen


# ---- requirements & effects in plain words ---------------------------------

METRIC = {"output": "output tokens", "input": "input tokens", "cache_read": "cache-read tokens",
          "messages": "messages", "active_days": "active days"}


def cond_text(cond: Sequence) -> str:
    family, metric, n = cond
    if metric == "active_days":
        return f"active on {n} days" + ("" if family == "any" else f" with {models.FAMILY_LABELS[family]}")
    return f"{fmt_tokens(n)} {METRIC[metric]} on {models.FAMILY_LABELS[family]}"


def requirement_html(requires: Sequence) -> str:
    if not requires:
        return "always unlocked"
    alts = [list(a) for a in requires]
    if len(alts) > 1 and all(len(a) == 1 for a in alts) and len({(a[0][1], a[0][2]) for a in alts}) == 1:
        _, metric, n = alts[0][0]
        fams = " <b>OR</b> ".join(esc(models.FAMILY_LABELS[a[0][0]]) for a in alts)
        return f"{fmt_tokens(n)} {METRIC[metric]} on {fams}"
    return " <b>OR</b> ".join(" <b>AND</b> ".join(esc(cond_text(c)) for c in a) for a in alts)


def stage_pct(stages: int) -> str:
    mult = 1 + battle.STAGE_STEP * stages if stages >= 0 else 1 / (1 + battle.STAGE_STEP * -stages)
    return f"{(mult - 1) * 100:+.0f}%"


def effect_words(skill: content.Skill) -> List[str]:
    eff = skill.effect or {}
    out: List[str] = []
    if "multi" in eff:
        lo, hi = eff["multi"]["min"], eff["multi"]["max"]
        out.append(f"hits {lo} times" if lo == hi else f"hits {lo}–{hi} times")
    if "first_strike" in eff:
        out.append("always moves first in round 1" if skill.kind == "passive" else "priority: strikes first")
    if "burn" in eff:
        b = eff["burn"]
        out.append(f"{b['chance']}% chance to burn for {b['turns']} turns (−{battle.BURN_PCT}% max HP per turn)")
    if "soak" in eff:
        s = eff["soak"]
        out.append(f"{s['chance']}% chance to soak for {s['turns']} turns "
                   f"(speed −{round((1 - battle.SOAK_SPEED) * 100)}%)")
    if "root" in eff:
        r = eff["root"]
        out.append(f"{r['chance']}% chance to root for {r['turns']} turns "
                   f"({battle.ROOT_SKIP}% chance to lose each turn)")
    if "stun" in eff:
        out.append(f"{eff['stun']['chance']}% chance to stun (foe skips a turn)")
    if "drain" in eff:
        out.append(f"heals {round(eff['drain']['ratio'] * 100)}% of damage dealt")
    if "recoil" in eff:
        out.append(f"takes {round(eff['recoil']['ratio'] * 100)}% of damage dealt as recoil")
    if "stat" in eff:
        st = eff["stat"]
        who = "own" if st.get("target", "self") == "self" else "foe's"
        out.append(f"{who} {battle.STAT_LABEL[st['stat']]} {stage_pct(st['stages'])} for {st.get('turns', 3)} turns")
    if "shield" in eff:
        out.append(f"shield worth {eff['shield']['pct']}% of max HP")
    if "heal" in eff:
        out.append(f"restores {eff['heal']['pct']}% of max HP")
    if "dodge" in eff:
        out.append(f"{battle.DODGE_EVADE}% evasion for {eff['dodge']['turns']} turns")
    if "crit" in eff:
        out.append(f"+{eff['crit']['bonus']}% crit chance" + (" for 3 turns" if skill.kind != "attack" else ""))
    if "thorns" in eff:
        out.append(f"attackers take {eff['thorns']['pct']}% of their damage back")
    if "regen" in eff:
        out.append(f"regains {eff['regen']['pct']}% max HP every round")
    if "resist" in eff:
        out.append(f"takes half damage from {eff['resist']['element']} attacks")
    if "sturdy" in eff:
        out.append("survives one knockout blow with 1 HP")
    return out


def upper_first(text: str) -> str:
    return text[:1].upper() + text[1:]


def title_case(key: str) -> str:
    return key.replace("_", " ").title()


# ---- battle simulations -----------------------------------------------------


def fighter(sid: str, level: int, seed: str, name: Optional[str] = None) -> dict:
    """A snapshot with a plausible unlocked loadout, built like battle.wild_opponent
    but for a fixed species (deterministic per seed)."""
    sp = content.SPECIES[sid]
    rng = random.Random(int(hashlib.sha256(f"site:{seed}".encode()).hexdigest(), 16))
    unlocked = battle._unlockable(sp, level, rng)
    actives = [s for s in unlocked if s.kind != "passive"]
    attacks = sorted((s for s in actives if s.kind == "attack"), key=lambda s: (-s.power, s.id))
    loadout = [attacks[0]]
    rest = [s for s in actives if s is not attacks[0]]
    loadout += rng.sample(rest, min(battle.LOADOUT_SIZE - 1, len(rest)))
    return {
        "trainer": "site", "name": name or sp.name, "species": sid, "element": sp.element,
        "level": level, "form": 0, "stats": battle.stats_for(sid, level),
        "skills": [s.battle_dict() for s in loadout],
        "passives": [s.battle_dict() for s in unlocked if s.kind == "passive"],
        "appearance": {"species": sid, "palette": dict(sp.palette), "eyes": "round", "accessories": [],
                       "badges": [], "mutations": sorted({s.mutation for s in unlocked if s.mutation})},
        "content_version": content.CONTENT_VERSION,
    }


RALLY_RE = re.compile(r"\brall(?:y|ies)\b", re.I)


class Stats:
    def __init__(self) -> None:
        self.battles = 0
        self.rounds = 0
        self.timeouts = 0
        self.wins: Counter = Counter()
        self.games: Counter = Counter()
        self.uses: Dict[str, Counter] = defaultdict(Counter)
        self.dmg: Dict[str, Counter] = defaultdict(Counter)
        self.moves: Counter = Counter()
        self.skill_el: Dict[Tuple[str, str], str] = {}
        self.skill_kind: Dict[Tuple[str, str], str] = {}
        self.eff: Counter = Counter()
        self.attacks = 0
        self.hits = 0
        self.crits = 0
        self.rally_battles = 0
        self.low_rally = [0, 0]  # [count, wins]
        self.low_plain = [0, 0]

    def add(self, r: dict) -> None:
        sp = {"a": r["a"]["species"], "b": r["b"]["species"]}
        win = r["winner"]
        self.battles += 1
        self.rounds += r["rounds"]
        self.games[(sp["a"], sp["b"])] += 1
        self.wins[(sp["a"], sp["b"])] += win == "a"
        self.games[(sp["b"], sp["a"])] += 1
        self.wins[(sp["b"], sp["a"])] += win == "b"
        max_hp = {s: r[s]["stats"]["hp"] for s in "ab"}
        low, rallied, fainted = set(), set(), False
        for e in r["events"]:
            for s in "ab":
                if 0 < e["hp"][s] < battle.RALLY_HP * max_hp[s]:
                    low.add(s)
            if e["type"] == "faint":
                fainted = True
            if e["type"] != "move":
                continue
            side = e["actor"]
            key = (sp[side], e["skill_name"])
            self.uses[sp[side]][e["skill_name"]] += 1
            self.dmg[sp[side]][e["skill_name"]] += e["damage"]
            self.moves[sp[side]] += 1
            self.skill_el[key] = e["element"]
            self.skill_kind[key] = e["kind"]
            if e["kind"] == "attack":
                self.attacks += 1
                if e["hit"]:
                    self.hits += 1
                    self.crits += bool(e["crit"])
                    self.eff[e["effectiveness"]] += 1
                if RALLY_RE.search(e["text"]):
                    rallied.add(e["target"])
        self.timeouts += not fainted
        self.rally_battles += bool(rallied)
        for s in sorted(low):
            bucket = self.low_rally if s in rallied else self.low_plain
            bucket[0] += 1
            bucket[1] += win == s

    def winrate(self, x: str, y: str) -> float:
        return self.wins[(x, y)] / self.games[(x, y)]

    def overall(self, x: str) -> float:
        w = sum(self.wins[(x, y)] for y in content.SPECIES if y != x)
        g = sum(self.games[(x, y)] for y in content.SPECIES if y != x)
        return w / g


def run_level(level: int) -> Stats:
    st = Stats()
    for x in content.SPECIES:
        for y in content.SPECIES:
            for k in range(PER_PAIR):
                a = fighter(x, level, f"{level}:{x}:{y}:{k}:a")
                b = fighter(y, level, f"{level}:{x}:{y}:{k}:b")
                st.add(battle.simulate(a, b, f"site:{level}:{x}:{y}:{k}"))
    return st


def run_gap() -> List[Tuple[int, float, int]]:
    """Win rate of a creature at level L against a Lv GAP_BASE creature."""
    out = []
    for lvl in GAP_LEVELS:
        wins = games = 0
        for x in content.SPECIES:
            for y in content.SPECIES:
                for k in range(GAP_PER_PAIR):
                    me = fighter(x, lvl, f"gap:{lvl}:{x}:{y}:{k}:me")
                    them = fighter(y, GAP_BASE, f"gap:{lvl}:{x}:{y}:{k}:them")
                    pair = (me, them) if k % 2 == 0 else (them, me)
                    r = battle.simulate(*pair, f"site-gap:{lvl}:{x}:{y}:{k}")
                    my_side = "a" if k % 2 == 0 else "b"
                    wins += r["winner"] == my_side
                    games += 1
        out.append((lvl, wins / games, games))
    return out


# ---- sample battle ----------------------------------------------------------


def sample_snapshots() -> Tuple[dict, dict]:
    def snap(sid: str, name: str, trainer: str, level: int, skill_keys: Sequence[str], app: dict) -> dict:
        sp = content.SPECIES[sid]
        skills = [sp.skill(f"{sid}.{k}").battle_dict() for k in skill_keys]
        appearance = sprites.default_appearance(sid)
        appearance.update(app)
        return {"trainer": trainer, "name": name, "species": sid, "element": sp.element, "level": level,
                "form": 0, "stats": battle.stats_for(sid, level), "skills": skills, "passives": [],
                "appearance": appearance, "content_version": content.CONTENT_VERSION}

    a = snap("emberkit", "Blaze", "you", 20, ["fire_breath", "ember_nip", "quick_pounce", "flame_mane"],
             {"eyes": "fierce", "accessories": ["scarf"], "mutations": ["flame_mane"]})
    b = snap("pebblop", "Pebs", "mira", 20, ["rockslide", "pebble_toss", "harden", "tremor"],
             {"accessories": ["tophat"]})
    return a, b


def pick_sample_battle() -> dict:
    a, b = sample_snapshots()
    best, best_score = None, -1
    for i in range(300):
        r = battle.simulate(a, b, f"promptlings-site-{i}")
        ev = r["events"]
        score = 0
        score += 4 * any(e["skill_name"] == "Fire Breath" and e["hit"] and e["effectiveness"] == 0.25 for e in ev)
        score += 3 * any(e["type"] == "move" and RALLY_RE.search(e["text"]) for e in ev)
        score += 2 * any(e["type"] == "faint" for e in ev)
        score += 1 * any(e["crit"] for e in ev)
        score += 1 * (6 <= r["rounds"] <= 11)
        if score > best_score:
            best, best_score = r, score
    assert best is not None
    return best


# ---- page sections ----------------------------------------------------------


def section(id_: str, icon: str, title: str, lead: str, body: str) -> str:
    return (f'<section id="{id_}" class="sec"><div class="wrap">'
            f'<h2><span class="h2i" aria-hidden="true">{icon}</span>{esc(title)}</h2>'
            f'<p class="lead">{lead}</p>{body}</div></section>')


def radio_tabs(group: str, items: List[Tuple[str, str, str]], css: List[str], cls: str = "") -> str:
    """Pure-CSS tabs: items are (key, label_html, panel_html)."""
    inputs = "".join(f'<input type="radio" class="tab-in" name="{group}" id="{group}-{k}"'
                     f'{" checked" if i == 0 else ""}>' for i, (k, _, _) in enumerate(items))
    labels = "".join(f'<label for="{group}-{k}" class="tab">{lab}</label>' for k, lab, _ in items)
    panels = "".join(f'<div class="panel" id="{group}-p-{k}">{p}</div>' for k, _, p in items)
    for k, _, _ in items:
        css.append(f"#{group}-{k}:checked~.panels #{group}-p-{k}{{display:block}}"
                   f"#{group}-{k}:checked~.tablist [for={group}-{k}]{{background:var(--accent);color:#1c1a28;"
                   f"transform:translate(-2px,-2px);box-shadow:3px 3px 0 var(--shadow)}}"
                   f"#{group}-{k}:focus-visible~.tablist [for={group}-{k}]{{outline:3px solid var(--link)}}")
    return (f'<div class="tabs {cls}">{inputs}<div class="tablist">{labels}</div>'
            f'<div class="panels">{panels}</div></div>')


def hero(art: Art, rd: Readme, css: List[str]) -> str:
    row = "".join(
        f'<figure class="hero-mon">{art.animated(sp.id, sprites.default_appearance(sp.id), sp.name, i * 0.29)}'
        f'<figcaption>{el_chip(sp.element, sp.name)}</figcaption></figure>'
        for i, sp in enumerate(SPECIES))
    claude = rd.code_after("### Claude Code")
    codex = rd.code_after("### Codex CLI")
    codex_plugin = rd.find(r"`(codex plugin marketplace add [^`]+)`")

    def code(text: str) -> str:
        return (f'<div class="code"><pre><code>{esc(text)}</code></pre>'
                f'<button type="button" class="copy" data-copy="{esc(text)}" aria-label="Copy">copy</button></div>')

    tabs = radio_tabs("inst", [
        ("cc", "Claude Code", code(claude) + "<p>Restart Claude Code. Done.</p>"),
        ("cx", "Codex CLI", code(codex) + "<p>Restart Codex and run <code>/hooks</code> once to trust the hooks. "
                                         f"Or install it as a plugin: <code>{esc(codex_plugin)}</code>.</p>"),
        ("vs", "VS Code", code(codex) + "<p>The Codex VS Code extension shares <code>~/.codex</code> with the CLI, "
                                       "so the same installer covers it.</p>"),
    ], css, "install")
    cmds = " ".join(f"<code>{esc(c)}</code>" for c in rd.slash_commands())
    return f"""
<header class="hero" id="top"><div class="wrap">
  <h1>{logo_svg()}<span class="sr">Promptlings</span></h1>
  <p class="tagline">Pixel-art pets that grow on the tokens you already spend.</p>
  <p class="sub">A plugin for <b>Claude Code</b> and <b>Codex</b> (CLI &amp; VS Code). Hatch a starter, level it up
  with your usage, unlock skills by hitting goals on specific models, then battle your coworkers.</p>
  <div class="hero-row">{row}</div>
  <div class="hero-grid">
    <div class="card pad"><h3>Install</h3>{tabs}</div>
    <div class="card pad first-run"><h3>Then just start a session</h3>
      <ol class="steps-mini">
        <li><b>Pick a starter</b> from the six.</li><li><b>Name it.</b></li>
        <li><b>Describe its look</b> in your own words.</li><li><b>Lock it in.</b> It's yours.</li>
      </ol>
      <p>Your agent runs the hatching with you the first time. After that, ask <i>"show my promptling"</i> or
      use {cmds}.</p>
      <p class="muted">Same creature in every agent: it lives in <code>~/.promptlings/</code>, fed by all of them.</p>
    </div>
  </div>
</div></header>"""


def matchups(el: str) -> Tuple[List[str], List[str]]:
    strong = [d for d in EL_ORDER[:6] if elements.effectiveness(el, d) > 1]
    weak = [a for a in EL_ORDER[:6] if elements.effectiveness(a, el) > 1]
    return strong, weak


def starters_section(art: Art) -> str:
    cards = []
    for sp in SPECIES:
        lv50 = content.stats_for(sp.base, 50)
        bars = "".join(
            f'<div class="stat"><span>{k.upper()}</span><div class="bar" role="img" aria-label="{k} {v}">'
            f'<i style="width:{v}%"></i></div><b>{v}</b><em>{lv50[k]}</em></div>'
            for k, v in sp.base.items())
        strong, weak = matchups(sp.element)
        starter_moves = ", ".join(esc(s.name) for s in sp.skills if s.tier == 0)
        cards.append(f"""
<article class="card mon" style="--el:{element_color(sp.element)}">
  <div class="mon-art">{art.img(sp.id, sprites.default_appearance(sp.id), sp.name)}</div>
  <div class="mon-body">
    <h3>{esc(sp.name)} {el_chip(sp.element)}</h3>
    <p>{esc(sp.blurb)}</p>
    <div class="stats"><div class="stat head"><span></span><span class="muted">base</span><b></b><em>Lv 50</em></div>{bars}</div>
    <p class="mu"><span>Hits hard:</span> {" ".join(el_chip(e) for e in strong)}</p>
    <p class="mu"><span>Fears:</span> {" ".join(el_chip(e) for e in weak)}</p>
    <p class="muted small">Starts with {starter_moves}.</p>
  </div>
</article>""")
    note = (f"Battle stats = base × (1 + 0.04·(level−1)) × form bonus; HP gets an extra ×2.5. "
            f"Bars show base stats; the last column is level 50.")
    return section("starters", "🥚", "The six starters", note, f'<div class="grid3">{"".join(cards)}</div>')


def type_chart_section(art: Art) -> str:
    head = "".join(f'<th scope="col" title="{e}"><span class="hdr"><span aria-hidden="true">{elements.ELEMENT_EMOJI[e]}</span>'
                   f'<small>{e[:4]}</small></span></th>' for e in EL_ORDER)
    rows = []
    for att in EL_ORDER:
        cells = []
        for dfn in EL_ORDER:
            m = elements.effectiveness(att, dfn)
            strength = abs(math.log(m)) / math.log(4) if m != 1 else 0
            style, light = diverging(1 if m > 1 else (-1 if m < 1 else 0), strength)
            flavor = elements.MATCHUP_FLAVOR.get((att, dfn))
            desc = elements.describe(m) or "normal damage"
            tip = f"{att} → {dfn}: {mult_label(m)} ({desc})" + (f" — {flavor}" if flavor else "")
            cells.append(f'<td style="{style}" class="{"lt" if light else ""}" title="{esc(tip)}">'
                         f'{"·" if m == 1 else mult_label(m)}</td>')
        rows.append(f'<tr><th scope="row">{elements.ELEMENT_EMOJI[att]} {att}</th>{"".join(cells)}</tr>')
    legend = "".join(
        f'<span class="lg"><i style="{diverging(1 if m > 1 else -1, abs(math.log(m)) / math.log(4))[0]}"></i>'
        f'{mult_label(m)} {esc(elements.describe(m))}</span>'
        for m in (elements.SUPER, 1.25, elements.RESIST, elements.HOPELESS))
    fire = content.SPECIES["emberkit"].skill("emberkit.fire_breath")
    m = elements.effectiveness("ember", "stone")
    callout = f"""
<div class="card pad callout">
  <div class="vs">{art.img("emberkit", sprites.default_appearance("emberkit"), "Emberkit")}
    <span class="vs-arrow" aria-hidden="true">🔥→</span>
    {art.img("pebblop", sprites.default_appearance("pebblop"), "Pebblop")}</div>
  <div><p class="big">{esc(fire.name)} vs stone: <b>{mult_label(m)}</b></p>
  <p>"{esc(fire.name)} {esc(elements.MATCHUP_FLAVOR[("ember", "stone")])}…" Pack a backup move, or let the
  commentator roast your loadout. Volt has the same problem: it
  {esc(elements.MATCHUP_FLAVOR[("volt", "stone")])} ({mult_label(elements.effectiveness("volt", "stone"))}).</p>
  <p class="muted small">Same-element moves get a ×{battle.STAB:g} bonus. Resist passives halve a matching element.</p></div>
</div>"""
    body = f"""
<div class="type-wrap">
<div class="scroll"><table class="heat types"><caption>Attacker (row) vs defender (column). Hover a cell for the flavor line.</caption>
<thead><tr><th scope="col">atk ↓ / def →</th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table></div>
<div>{callout}<div class="legend">{legend}<span class="lg"><i style="background:var(--mid)"></i>· ×1</span></div></div>
</div>"""
    return section("types", "🔥", "Type chart",
                   "Six elements in a loop of grudges, plus rare <b>glitch</b> (×1.25 against everything) "
                   "and plain <b>neutral</b> moves.", body)


BRANCH_COL = {"power": 1, "endurance": 2, "mastery": 3}
BRANCH_INFO = {
    "power": ("💥", "Power", "raw output on Opus or OpenAI/Codex"),
    "endurance": ("🛡️", "Endurance", "long-context input on Sonnet or OpenAI/Codex"),
    "mastery": ("🎯", "Mastery", "messages + active days, any model"),
}


def skill_node(art: Art, sp: content.Species, s: content.Skill, names: Dict[str, str]) -> str:
    cls = ["node", f"k-{s.kind}", f"b-{s.branch}"]
    style = f"--el:{element_color(s.element)}"
    if s.branch in BRANCH_COL:
        style += f";--c:{BRANCH_COL[s.branch]};--r:{s.tier + 2}"
        if s.prereqs:
            cls.append("chain")
    nums = []
    if s.kind == "attack":
        nums.append(f"PWR <b>{s.power}</b>")
    if s.kind != "passive":
        nums.append(f"ACC <b>{s.accuracy}%</b>")
    fx = effect_words(s)
    flavor, hint = s.flavor, ""
    if flavor.startswith("Secret:") and ". " in flavor:
        hint, flavor = flavor[len("Secret:"):].split(". ", 1)
    mut = ""
    if s.mutation:
        app = sprites.default_appearance(sp.id)
        app["mutations"] = [s.mutation]
        mut = (f'<div class="mut">{art.img(f"{sp.id}-m-{s.mutation}", app, f"{sp.name} with {title_case(s.mutation)}", "mini")}'
               f'<span>Changes its look:<br><b>{esc(title_case(s.mutation))}</b></span></div>')
    pre = ""
    if s.prereqs and s.branch == "capstone":
        pre = f'<p class="pre">after {" + ".join(esc(names[p]) for p in s.prereqs)}</p>'
    req = requirement_html(s.requires)
    hint_html = ""
    return f"""<div class="{" ".join(cls)}" style="{style}">
<div class="nh"><span class="dot" aria-hidden="true">{elements.ELEMENT_EMOJI.get(s.element, "")}</span><b>{esc(s.name)}</b>
<span class="kind">{esc(s.kind)}</span></div>
<div class="nums">{el_chip(s.element)}{"".join(f"<span>{n}</span>" for n in nums)}</div>
{f'<p class="fx">{esc(upper_first("; ".join(fx)))}.</p>' if fx else ""}
<p class="fl">{esc(flavor)}</p>{hint_html}{pre}
<p class="req">{"🤫 <b class='hn'>Secret hint:</b>" if hint else '<span aria-hidden="true">🔓</span>'} {req}</p>{mut}</div>"""


def skills_section(art: Art, css: List[str]) -> str:
    items = []
    for sp in SPECIES:
        names = {s.id: s.name for s in sp.skills}
        starters = [s for s in sp.skills if s.tier == 0]
        heads = "".join(
            f'<div class="bhead" style="--c:{BRANCH_COL[b]}"><b>{icon} {label}</b><span>{esc(desc)}</span></div>'
            for b, (icon, label, desc) in BRANCH_INFO.items())
        start = (f'<div class="start-strip"><b>Starting moves</b>'
                 + "".join(f'<span>{el_chip(s.element, s.name)} PWR {s.power} · ACC {s.accuracy}%</span>'
                           for s in starters) + "</div>")
        branch_nodes = []
        for b in BRANCH_COL:
            icon, label, desc = BRANCH_INFO[b]
            branch_nodes.append(f'<div class="bhead m-only"><b>{icon} {label}</b><span>{esc(desc)}</span></div>')
            branch_nodes += [skill_node(art, sp, s, names) for s in sorted(
                (s for s in sp.skills if s.branch == b), key=lambda s: s.tier)]
        cap = [skill_node(art, sp, s, names) for s in sp.skills if s.branch == "capstone"]
        sec = [skill_node(art, sp, s, names) for s in sp.skills if s.branch == "secret"]
        panel = (f'<div class="tree">{start}<div class="d-only heads">{heads}</div>{"".join(branch_nodes)}'
                 f'<div class="join d-only" aria-hidden="true"></div>'
                 f'<div class="capwrap"><div class="tag">👑 Capstone</div>{"".join(cap)}</div>'
                 f'<div class="secwrap"><div class="tag">🤫 Secret</div>{"".join(sec)}</div></div>')
        label = (f'{art.img(sp.id, sprites.default_appearance(sp.id), sp.name, "tabimg")}'
                 f'<span>{esc(sp.name)}</span>')
        items.append((sp.id, label, panel))
    lead = ("Every species has three branches of three tiers, a capstone that needs two branches finished, and a "
            "secret. Token goals on specific model families earn skills, so Claude-only and Codex-only "
            "players can both get there. Earned skills wait until you choose to learn them, one at a time.")
    return section("skills", "🌳", "Skill trees", lead, radio_tabs("tree", items, css, "species-tabs"))


def levels_section() -> str:
    rows = []
    tiers = [(1, "Tier 1"), (2, "Tier 2"), (3, "Tier 3"), (4, "Capstone")]
    heavy_xp = HEAVY_OUT + HEAVY_IN // 50
    for t, name in tiers:
        mastery = f"{content.MSG[t]:,} msgs<br>+ {content.DAYS[t]} days" if t in content.MSG else "—"
        days = content.OUT[t] / HEAVY_OUT
        rows.append(f"<tr><th scope=row>{name}<br><small>~Lv {battle.TIER_LEVEL[t]}</small></th>"
                    f"<td>{fmt_tokens(content.OUT[t])}</td><td>{fmt_tokens(content.INP[t])}</td><td>{mastery}</td>"
                    f"<td>~{days:.0f} day{'s' if round(days) != 1 else ''}</td></tr>")
    table = f"""<div class="scroll"><table class="tbl"><caption>Unlock thresholds per skill tier</caption>
<thead><tr><th>Tier</th><th>Power<br><small>output</small></th><th>Endurance<br><small>input</small></th>
<th>Mastery<br><small>any model</small></th><th>Heavy user<br><small>power branch</small></th></tr></thead>
<tbody>{"".join(rows)}</tbody></table></div>"""

    # level curve: x = level, y = XP (log scale)
    W, H, L, R, T, B = 560, 300, 58, 14, 18, 42
    lo, hi = 3, 8  # 1k .. 100M
    xs = lambda lvl: L + (lvl - 1) / 49 * (W - L - R)  # noqa: E731
    ys = lambda xp: T + (hi - math.log10(max(xp, 10 ** lo))) / (hi - lo) * (H - T - B)  # noqa: E731
    pts = [(lv, state.xp_for_level(lv)) for lv in range(2, 51)]
    path = "M" + " L".join(f"{xs(lv):.1f} {ys(x):.1f}" for lv, x in pts)
    grid = "".join(
        f'<line x1="{L}" x2="{W - R}" y1="{ys(10 ** e):.1f}" y2="{ys(10 ** e):.1f}" class="gl"/>'
        f'<text x="{L - 8}" y="{ys(10 ** e) + 4:.1f}" class="tk" text-anchor="end">{fmt_tokens(10 ** e)}</text>'
        for e in range(lo, hi + 1))
    xt = "".join(f'<text x="{xs(lv):.1f}" y="{H - B + 18}" class="tk" text-anchor="middle">{lv}</text>'
                 for lv in (1, 10, 20, 30, 40, 50))
    dots = "".join(f'<circle cx="{xs(lv):.1f}" cy="{ys(x):.1f}" r="5" class="hit"><title>Lv {lv}: '
                   f'{x:,} XP</title></circle>' for lv, x in pts)
    marks, mlegend = [], []
    for i, (d, label) in enumerate(((1, "1 day"), (7, "1 week"), (state.NEST_EGG_DAYS, f"{state.NEST_EGG_DAYS} days (the nest egg)"),
                                    (42, "6 weeks")), 1):
        lv = state.level_for_xp(heavy_xp * d)
        x = state.xp_for_level(lv)
        cx, cy = xs(lv), ys(x)
        marks.append(f'<g><title>{esc(label)} of heavy use: Lv {lv}</title><circle cx="{cx:.1f}" cy="{cy:.1f}" r="10" class="mk"/>'
                     f'<text x="{cx:.1f}" y="{cy + 4.5:.1f}" class="mn" text-anchor="middle">{i}</text></g>')
        mlegend.append(f'<li><span class="mnum">{i}</span>{esc(label)} → <b>Lv {lv}</b></li>')
    chart = f"""<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-labelledby="lvl-t lvl-d">
<title id="lvl-t">XP needed per level</title><desc id="lvl-d">Log-scale curve from 5,000 XP at level 2 to
{state.xp_for_level(50):,} XP at level 50, with heavy-user milestones.</desc>
{grid}{xt}<text x="{(L + W - R) / 2:.0f}" y="{H - 6}" class="tk" text-anchor="middle">level</text>
<path d="{path}" class="ln"/>{dots}{"".join(marks)}</svg>"""
    body = f"""<div class="two">
<div class="card pad"><h3>Level curve</h3>
<p class="formula"><code>xp = output + input / 50</code><br><code>level = 1 + (xp / 5000)<sup>0.4</sup></code> (max {state.MAX_LEVEL})</p>
{chart}<ol class="mlegend">{"".join(mlegend)}</ol><p class="muted small">Milestones assume a heavy user (~{fmt_tokens(HEAVY_OUT)} output + {fmt_tokens(HEAVY_IN)}
input a day = {fmt_tokens(heavy_xp)} XP/day). New creatures start with a {state.NEST_EGG_DAYS}-day nest egg of past usage: the skills it earns wait as upgrades for you to pick.</p></div>
<div class="card pad"><h3>Unlock thresholds</h3>{table}
<p class="muted small">Power and endurance accept either model family listed on the skill. Capstones need
{fmt_tokens(content.OUT[4])} output <b>or</b> {fmt_tokens(content.INP[4])} input on any model, plus both prerequisite skills.
The ~Lv under each tier is what the battle engine assumes for wild creatures.</p></div></div>"""
    return section("levels", "📈", "Levels & unlocks",
                   "Input is cheap (cache reads count), output is precious: XP weighs them 50:1.", body)


def heat_table(st: Stats, level: int) -> str:
    head = "".join(f'<th scope="col" title="{sp.name}"><span class="hdr">{elements.ELEMENT_EMOJI[sp.element]}'
                   f'<small>{esc(sp.name[:4])}</small></span></th>' for sp in SPECIES)
    rows = []
    for x in SPECIES:
        cells = []
        for y in SPECIES:
            if x.id == y.id:
                cells.append('<td class="mirror" title="mirror match">—</td>')
                continue
            p = st.winrate(x.id, y.id)
            style, light = diverging(p - 0.5, abs(p - 0.5) / 0.3)
            cells.append(f'<td style="{style}" class="{"lt" if light else ""}" title="{esc(x.name)} beats '
                         f'{esc(y.name)} {pct(p)} of {st.games[(x.id, y.id)]} battles at Lv {level}">'
                         f'{round(p * 100)}</td>')
        rows.append(f'<tr><th scope="row">{elements.ELEMENT_EMOJI[x.element]} {esc(x.name)}</th>{"".join(cells)}</tr>')
    return (f'<table class="heat wins"><caption>Lv {level}: row\'s win % vs column</caption>'
            f'<thead><tr><th></th>{head}</tr></thead><tbody>{"".join(rows)}</tbody></table>')


def hbars(rows: List[Tuple[str, float, str, str]], vmax: float, ref: Optional[float] = None,
          label: str = "") -> str:
    """HTML bar chart rows: (label_html, value, color, value_text)."""
    out = []
    for lab, v, col, txt in rows:
        out.append(f'<div class="hb"><span class="hl">{lab}</span><span class="ht">'
                   f'<i style="width:{max(0.5, v / vmax * 100):.1f}%;background:{col}"></i></span>'
                   f'<b>{txt}</b></div>')
    refl = (f'<div class="ref" style="left:{ref / vmax * 100:.1f}%"><span>{esc(label)}</span></div>'
            if ref is not None else "")
    return f'<div class="hbars">{refl}{"".join(out)}</div>'


EFF_CLASSES = ((1.6, "super"), (1.25, "glitchy"), (1.0, "normal"), (0.6, "resisted"), (0.25, "hopeless"))


def eff_bar(st: Stats, level: int) -> str:
    total = sum(st.eff.values())
    segs, legend = [], []
    for m, name in EFF_CLASSES:
        n = st.eff.get(m, 0)
        share = n / total
        strength = abs(math.log(m)) / math.log(4) if m != 1 else 0
        style, light = diverging(1 if m > 1 else (-1 if m < 1 else 0), strength)
        segs.append(f'<span class="seg {"lt" if light else ""}" style="{style};flex-grow:{n}" '
                    f'title="{name} {mult_label(m)}: {pct(share, 1)} of hits">'
                    f'{pct(share) if share >= 0.07 else ""}</span>')
        legend.append(f'<span class="lg"><i style="{style}"></i>{name} {mult_label(m)} <b>{pct(share, 1)}</b></span>')
    return (f'<div class="effrow"><span class="effl">Lv {level}</span><div class="stack" role="img" '
            f'aria-label="Effectiveness of {total} hits at level {level}">{"".join(segs)}</div></div>'
            f'<div class="legend sm">{"".join(legend)}</div>')


def line_chart(points: List[Tuple[int, float, int]]) -> str:
    W, H, L, R, T, B = 560, 260, 46, 14, 18, 40
    x0, x1 = GAP_LEVELS[0], GAP_LEVELS[-1]
    xs = lambda v: L + (v - x0) / (x1 - x0) * (W - L - R)  # noqa: E731
    ys = lambda p: T + (1 - p) * (H - T - B)  # noqa: E731
    grid = "".join(f'<line x1="{L}" x2="{W - R}" y1="{ys(p):.1f}" y2="{ys(p):.1f}" class="gl{" mid" if p == 0.5 else ""}"/>'
                   f'<text x="{L - 8}" y="{ys(p) + 4:.1f}" class="tk" text-anchor="end">{round(p * 100)}%</text>'
                   for p in (0, 0.25, 0.5, 0.75, 1))
    xt = "".join(f'<text x="{xs(v):.1f}" y="{H - B + 18}" class="tk" text-anchor="middle">{v}</text>'
                 for v in GAP_LEVELS)
    path = "M" + " L".join(f"{xs(v):.1f} {ys(p):.1f}" for v, p, _ in points)
    dots = "".join(
        f'<circle cx="{xs(v):.1f}" cy="{ys(p):.1f}" r="4.5" class="mk"><title>Lv {v} vs Lv {GAP_BASE}: '
        f'wins {pct(p)} of {n}</title></circle>'
        + (f'<text x="{xs(v):.1f}" y="{ys(p) - 10:.1f}" class="ml" text-anchor="middle">{pct(p)}</text>'
           if i % 2 == 1 else "")
        for i, (v, p, n) in enumerate(points))
    return f"""<svg class="chart" viewBox="0 0 {W} {H}" role="img" aria-labelledby="gap-t">
<title id="gap-t">Win rate of a level 20 to 40 creature against a level {GAP_BASE} creature</title>
{grid}<line x1="{xs(GAP_BASE):.1f}" x2="{xs(GAP_BASE):.1f}" y1="{T}" y2="{H - B}" class="gl mid"/>{xt}
<text x="{(L + W - R) / 2:.0f}" y="{H - 4}" class="tk" text-anchor="middle">your level (opponent is Lv {GAP_BASE})</text>
<path d="{path}" class="ln"/>{dots}</svg>"""


def battles_section(stats: Dict[int, Stats], gap: List[Tuple[int, float, int]]) -> str:
    lo, hi = STAT_LEVELS
    total = sum(s.battles for s in stats.values()) + sum(n for _, _, n in gap)
    tiles = []

    def tile(big: str, small: str) -> str:
        return f'<div class="tile"><b>{big}</b><span>{small}</span></div>'

    for lvl, s in stats.items():
        tiles.append(tile(f"{s.rounds / s.battles:.1f}", f"rounds per battle at Lv {lvl}"))
    hi_s = stats[hi]
    all_hits = sum(s.hits for s in stats.values())
    all_crits = sum(s.crits for s in stats.values())
    all_att = sum(s.attacks for s in stats.values())
    tiles.append(tile(pct(all_crits / all_hits, 1), f"of hits crit (base {battle.BASE_CRIT}%)"))
    tiles.append(tile(pct(1 - all_hits / all_att, 1), "of attacks miss or get dodged"))
    timeouts = sum(s.timeouts for s in stats.values()) / sum(s.battles for s in stats.values())
    tiles.append(tile(pct(timeouts, 1), f"go the full {battle.MAX_ROUNDS} rounds"))

    rally_b = sum(s.rally_battles for s in stats.values())
    battles_n = sum(s.battles for s in stats.values())
    rr = [sum(s.low_rally[i] for s in stats.values()) for i in (0, 1)]
    rp = [sum(s.low_plain[i] for s in stats.values()) for i in (0, 1)]
    rally = f"""<div class="card pad rally">
<h3>🔥 Underdog rally</h3>
<p>The first time a creature drops below {round(battle.RALLY_HP * 100)}% HP it has a {battle.RALLY_CHANCE}% chance to
rally: +{2 * 25}% attack, +25% speed.</p>
<div class="tiles">{tile(pct(rally_b / battles_n), "of battles see a rally")}
{tile(pct(rr[1] / rr[0]), f"comeback rate after rallying ({rr[0]:,} rallies)")}
{tile(pct(rp[1] / rp[0]), f"for low-HP creatures that didn't rally ({rp[0]:,})")}</div></div>"""

    rankings = []
    for lvl, s in stats.items():
        order = sorted(SPECIES, key=lambda sp: (-s.overall(sp.id), sp.id))
        rows = [(f"{elements.ELEMENT_EMOJI[sp.element]} {esc(sp.name)}", s.overall(sp.id),
                 element_color(sp.element), pct(s.overall(sp.id), 1)) for sp in order]
        rankings.append(f'<div class="card pad"><h3>Overall win rate · Lv {lvl}</h3>'
                        f'{hbars(rows, 1.0, 0.5, "50%")}</div>')

    # average damage per use (Lv hi), attack skills only
    dmg_rows = []
    for sp in SPECIES:
        for name, n in hi_s.uses[sp.id].items():
            if hi_s.skill_kind[(sp.id, name)] == "attack" and n >= 40:
                dmg_rows.append((hi_s.dmg[sp.id][name] / n, sp, name, n))
    dmg_rows.sort(key=lambda r: (-r[0], r[2]))
    top = dmg_rows[:12]
    dmg_chart = hbars([(f"{elements.ELEMENT_EMOJI.get(hi_s.skill_el[(sp.id, name)], '')} {esc(name)} "
                        f"<small>{esc(sp.name)}</small>", d, element_color(hi_s.skill_el[(sp.id, name)]), f"{d:.0f}")
                       for d, sp, name, n in top], top[0][0] * 1.05)

    usage_cards = []
    lo_s = stats[lo]
    for sp in SPECIES:
        names = sorted(set(hi_s.uses[sp.id]) | set(lo_s.uses[sp.id]),
                       key=lambda nm: (-hi_s.uses[sp.id][nm], -lo_s.uses[sp.id][nm], nm))[:6]
        trs = []
        for nm in names:
            el = hi_s.skill_el.get((sp.id, nm)) or lo_s.skill_el.get((sp.id, nm), "neutral")
            kind = hi_s.skill_kind.get((sp.id, nm)) or lo_s.skill_kind.get((sp.id, nm))
            u_lo = lo_s.uses[sp.id][nm] / lo_s.moves[sp.id] if lo_s.uses[sp.id][nm] else None
            u_hi = hi_s.uses[sp.id][nm] / hi_s.moves[sp.id] if hi_s.uses[sp.id][nm] else None
            d = (f"{hi_s.dmg[sp.id][nm] / hi_s.uses[sp.id][nm]:.0f}"
                 if u_hi and kind == "attack" else "—")
            trs.append(f'<tr><th scope="row"><span class="dotc" style="--el:{element_color(el)}"></span>{esc(nm)}</th>'
                       f'<td>{pct(u_lo) if u_lo else "—"}</td><td>{pct(u_hi) if u_hi else "—"}</td><td>{d}</td></tr>')
        usage_cards.append(f"""<div class="card pad use"><h3>{elements.ELEMENT_EMOJI[sp.element]} {esc(sp.name)}</h3>
<table class="tbl sm"><thead><tr><th>Most used</th><th>Lv {lo}</th><th>Lv {hi}</th><th>dmg</th></tr></thead>
<tbody>{"".join(trs)}</tbody></table></div>""")

    method = (f"<b>{total:,}</b> deterministic battles, simulated with the real engine every time this page is built. "
              f"Each species fights each species {PER_PAIR * 2}× per level (both sides), with loadouts drawn the "
              f"way wild opponents get theirs: branches unlocked up to the level's tier, the strongest attack plus "
              f"three random actives.")
    body = f"""
<div class="tiles wide">{"".join(tiles)}</div>
<div class="card pad heatcard"><h3>Who beats whom</h3><div class="heats">
<div class="scroll">{heat_table(stats[lo], lo)}</div><div class="scroll">{heat_table(stats[hi], hi)}</div></div>
<p class="muted small">Blue: the row wins more often. Red: it loses more. Hover a cell for the exact count.</p></div>
<div class="two">{"".join(rankings)}</div>
<div class="two">
<div class="card pad"><h3>Every fight is a gamble</h3>{line_chart(gap)}
<p class="muted small">Random species and loadouts on both sides, {gap[0][2]} battles per point. Damage rolls
×{battle.DAMAGE_ROLL[0]}–{battle.DAMAGE_ROLL[1]} keep upsets alive.</p></div>
<div class="card pad"><h3>Hardest hitters · Lv {hi}</h3><p class="muted small">Average HP damage per use, misses included.</p>
{dmg_chart}</div>
</div>
<div class="two">
<div class="card pad"><h3>How hits land</h3><p class="muted small">Type effectiveness of every attack that connected.</p>
{"".join(eff_bar(s, lvl) for lvl, s in stats.items())}</div>
{rally}
</div>
<h3 class="sub-h">Favorite moves</h3>
<p class="muted small">Share of each species' moves (the AI picks by expected damage and type matchup) and average damage at Lv {hi}.</p>
<div class="grid3">{"".join(usage_cards)}</div>"""
    return section("battles", "⚔️", "Battle stats", method, body)


def replay_section(art: Art, b: dict) -> str:
    doc = replay.html(b)
    a, d = b["a"], b["b"]
    winner = b[b["winner"]]["name"]
    items = []
    last_round = -1
    for e in b["events"]:
        r = e["round"]
        tag = f'<span class="rd">R{r}</span>' if r != last_round and r > 0 else '<span class="rd"></span>'
        last_round = r
        cls = e["type"]
        if e["effectiveness"] and e["effectiveness"] <= 0.25 and e["type"] == "move" and e["kind"] == "attack":
            cls += " hopeless"
        items.append(f'<li class="{cls}">{tag}{esc(e["text"])}</li>')
    loadout = lambda s: ", ".join(esc(k["name"]) for k in s["skills"])  # noqa: E731
    body = f"""
<figure class="replay">
<iframe title="Battle replay: {esc(a["name"])} vs {esc(d["name"])}" srcdoc="{esc(doc)}" loading="lazy"
 sandbox="allow-scripts allow-downloads"></iframe>
<figcaption><b>{esc(a["name"])}</b> (Emberkit, Lv {a["level"]}: {loadout(a)}) vs <b>{esc(d["name"])}</b>
(Pebblop, Lv {d["level"]}: {loadout(d)}). Seed <code>{esc(b["seed"])}</code>, {b["rounds"]} rounds, {esc(winner)} wins.
This is the exact file <code>promptlings replay &lt;id&gt; --open</code> produces, including the "Download video" button.</figcaption>
</figure>
<details class="card pbp"><summary>Read the play-by-play ({len(b["events"])} events)</summary><ol>{"".join(items)}</ol></details>"""
    return section("replay", "🎬", "A sample battle",
                   "Fire versus stone: a bad idea on paper. Battles are deterministic, so both machines compute "
                   "the same fight from the same seed.", body)


def cosmetics_section(art: Art, rd: Readme) -> str:
    base_sp = SPECIES
    acc = []
    for i, name in enumerate(content.ACCESSORIES):
        sp = base_sp[i % len(base_sp)]
        app = sprites.default_appearance(sp.id)
        app["accessories"] = [name]
        acc.append(f'<figure class="cell">{art.img(f"{sp.id}-a-{name}", app, f"{sp.name} wearing {title_case(name)}")}'
                   f'<figcaption>{esc(title_case(name))}<small>{esc(content.ACCESSORIES[name])}</small></figcaption></figure>')
    eyes = []
    for style in content.EYE_STYLES:
        app = sprites.default_appearance("emberkit")
        app["eyes"] = style
        eyes.append(f'<figure class="cell face">{art.face(f"emberkit-e-{style}", app, f"Emberkit with {style} eyes")}'
                    f'<figcaption>{esc(style)}</figcaption></figure>')
    muts = []
    for m in content.MUTATIONS:
        owners = [(sp, s) for sp in SPECIES for s in sp.skills if s.mutation == m]
        sp, s = owners[0]
        app = sprites.default_appearance(sp.id)
        app["mutations"] = [m]
        src = f"{s.name} ({sp.name})" if len(owners) == 1 else (
            "every species' secret" if m == "glitch_aura" else ", ".join(f"{x.name}" for _, x in owners))
        muts.append(f'<figure class="cell">{art.img(f"{sp.id}-m-{m}", app, f"{sp.name} with {title_case(m)}")}'
                    f'<figcaption>{esc(title_case(m))}<small>{esc(src)}</small></figcaption></figure>')
    badges = []
    for b, desc in content.BADGES.items():
        app = sprites.default_appearance("mossnap")
        app["badges"] = [b]
        badges.append(f'<figure class="cell">{art.img(f"mossnap-b-{b}", app, f"Mossnap with {title_case(b)}")}'
                      f'<figcaption>{esc(title_case(b))}<small>{esc(desc)}</small></figcaption></figure>')

    # onboarding example straight from the README, interpreted by describe.interpret
    text = rd.find(r'Describe its look.*?\*"([^"]+)"\*')
    words = describe.interpret(text)
    sid = "emberkit"
    before = sprites.default_appearance(sid)
    preset = sprites.default_appearance(sid)
    preset["palette"].update({k: state.parse_color(v) for k, v in words.colors.items()})
    if words.eyes:
        preset["eyes"] = words.eyes
    preset["accessories"] = list(words.accessories)
    scar = "16,9=#e04848 15,10=#e04848 14-16,11=#e04848 15,12=#e04848 14,13=#e04848"
    painted = dict(preset)
    painted["paint"] = describe.parse_paint(scar)
    applied = ", ".join(esc(x) for x in words.applied())
    flow = f"""<div class="card pad flow">
<h3>Make it yours (once)</h3>
<p>During onboarding you describe the look in plain words. Presets catch what they can; the agent paints the rest
pixel by pixel. Then you lock it in with <code>promptlings seal</code>: from then on it looks the way it looks.
Only skills (mutations) and battles (badges) change it after that.</p>
<p class="quote">"{esc(text)}"</p>
<div class="steps3">
<figure>{art.img("ob-before", before, "Default Emberkit")}<figcaption>1 · Default</figcaption></figure>
<span class="arr" aria-hidden="true">→</span>
<figure>{art.img("ob-preset", preset, "Emberkit after presets")}<figcaption>2 · Presets: {applied}</figcaption></figure>
<span class="arr" aria-hidden="true">→</span>
<figure>{art.img("ob-paint", painted, "Emberkit with a painted lightning scar")}<figcaption>3 · Painted: "{esc(words.leftover)}"</figcaption></figure>
</div>
<div class="code"><pre><code>promptlings customize --paint "{esc(scar)}"</code></pre></div>
<p class="muted small">Paint is a pixel overlay on the 32×32 canvas (max {sprites.MAX_PAINT} pixels), applied after
accessories and before badges. Free-text description: up to {describe.MAX_DESCRIPTION} characters.</p></div>"""
    body = f"""{flow}
<h3 class="sub-h">Accessories <small>one per slot</small></h3><div class="gallery">{"".join(acc)}</div>
<h3 class="sub-h">Eyes</h3><div class="gallery">{"".join(eyes)}</div>
<h3 class="sub-h">Mutations <small>earned from skills</small></h3><div class="gallery">{"".join(muts)}</div>
<h3 class="sub-h">Badges <small>earned in the arena</small></h3><div class="gallery">{"".join(badges)}</div>"""
    return section("looks", "🎩", "Cosmetics",
                   f"{len(content.ACCESSORIES)} accessories, {len(content.EYE_STYLES)} eye styles, "
                   f"{len(content.NAMED_COLORS)} named colors (or any hex), {len(content.MUTATIONS)} mutations and "
                   f"free-hand paint.", body)


def arena_section(art: Art, rd: Readme) -> str:
    git_cmd = rd.find(r"^(promptlings arena setup --git .+)$", re.M)
    dir_cmd = rd.find(r"`(promptlings arena setup --dir [^`]+)`")
    every = autosync.DEFAULT_INTERVAL // 60
    sample = fighter("emberkit", 23, "arena-card", "Blaze")
    digest = battle.snapshot_digest(sample, "c0ffee")
    power = sum(sample["stats"].values())
    lo_rumor, hi_rumor = round(power * 0.8 / 10) * 10, round(power * 1.2 / 10) * 10
    band = state.level_band(sample["level"])
    card = f"""<div class="fuzzy card pad">{art.img("emberkit", sprites.default_appearance("emberkit"), "Emberkit card", "blur")}
<div><b>Blaze</b> <span class="muted">· Emberkit {el_chip("ember")}</span><br>
Lv <b>{band}</b> · power rumor <b>{lo_rumor}–{hi_rumor}</b>?<br><span class="muted small">real: Lv {sample["level"]}, power {power}</span></div></div>"""

    steps = [
        ("a", "Challenger", "seals", f'Hashes its exact creature: <code>sha256(snapshot + salt)</code> = '
                                     f'<code>{digest[:16]}…</code>. Only the hash goes to the arena.'),
        ("b", "Defender", "peeks", f"Sees only the fuzzy card: a level band and a power rumor that can be off by "
                                   f"±20%.{card}"),
        ("b", "Defender", "accepts", "Reveals its own snapshot. (Or declines, or decides later.)"),
        ("a", "Challenger", "reveals", "Its Promptling reveals the sealed snapshot automatically. Anyone can check it "
                                      "against the hash, so no swapping in a stronger creature."),
        ("x", "Both", "fight", "Seed = <code>sha256(salt_a + salt_b + id)</code>. Both machines compute the identical "
                              "battle and get the replay."),
    ]
    step_html = "".join(f'<li class="lane-{side}"><span class="who">{who}</span><b>{verb}</b><div>{txt}</div></li>'
                        for side, who, verb, txt in steps)
    fmin, fmax = battle.FORM_RANGE
    sp = content.SPECIES["emberkit"]
    form_rows = "".join(
        f"<tr><th scope=row>{f:+d}</th><td>×{(1 + 0.02 * f):.2f}</td>"
        f"<td>{content.stats_for(sp.base, 30, f)['atk']}</td></tr>" for f in (fmin, 0, fmax))
    badge_imgs = "".join(
        art.img(f"mossnap-b-{b}", dict(sprites.default_appearance("mossnap"), badges=[b]), title_case(b), "mini")
        for b in content.BADGES)
    body = f"""
<div class="grid3">
<div class="card pad"><h3>1 · Connect once</h3><p>Make an <b>empty private repo</b> your team can reach:</p>
<div class="code"><pre><code>{esc(git_cmd)}</code></pre></div><p>No git? Any shared folder works:</p>
<div class="code"><pre><code>{esc(dir_cmd)}</code></pre></div>
<p class="muted small">Nothing is published to the internet. Access is whatever your git host or file share allows.</p></div>
<div class="card pad"><h3>2 · Auto-sync</h3><p>After setup the arena syncs in the background every <b>{every} minutes</b>
while you work. Ask <i>"who's in the arena?"</i> or <i>"challenge mira"</i>.</p>
<div class="popup" role="img" aria-label="Challenge popup with Accept, Decline and Decide later">
<div class="popup-h">⚔️ mira challenges you!</div><p>"your rock is mid"</p>
<div class="popup-b"><span>Accept</span><span>Decline</span><span>Decide later</span></div></div>
<p class="muted small">Claude Code shows a native question dialog; in Codex the agent asks in chat.</p></div>
<div class="card pad"><h3>3 · Stakes</h3><p>Win: form <b>+1</b>. Lose: form <b>−1</b>. Form lives in
[{fmin}, +{fmax}]; each point is 2% on all stats.</p>
<table class="tbl sm"><thead><tr><th>Form</th><th>Stats</th><th>Emberkit ATK, Lv 30</th></tr></thead><tbody>{form_rows}</tbody></table>
<div class="badges">{badge_imgs}<p class="small">{state.STREAK_FOR_CROWN} wins in a row earn a crown. A loss earns a bandage.
Wild battles (<code>promptlings wild</code>) never change form.</p></div></div>
</div>
<div class="card pad cr"><h3>Commit–reveal: fair, but still a gamble</h3><ol class="lanes">{step_html}</ol>
<p class="muted small">Unanswered challenges expire after {arena.CHALLENGE_TTL.days} days. A challenger who never reveals
forfeits after {arena.REVEAL_TTL.days} days. Token counts come from each player's own machine, so this is a game for
coworkers who trust each other, not an anti-cheat system.</p></div>"""
    return section("arena", "🏟️", "The arena",
                   "Challenge coworkers through a private git repo or a shared folder. You never see their exact "
                   "creature before the fight.", body)


# ---- styles & script --------------------------------------------------------

CSS = r"""
:root{--bg:#f6f1e6;--panel:#fffdf7;--soft:#ece4d2;--ink:#1c1a28;--muted:#5d586e;--line:#1c1a28;--edge:#cfc4ac;
--accent:#ffcc33;--link:#2f55c8;--pos:#2f6fde;--neg:#d8413a;--mid:#ebe6db;--shadow:#1c1a28;--code:#1e1b2b;
--code-ink:#f2eefc;color-scheme:light}
@media (prefers-color-scheme:dark){:root{--bg:#14121c;--panel:#1f1c2b;--soft:#2c2840;--ink:#f2eefc;--muted:#aaa4c2;
--line:#4d4669;--edge:#4a4462;--link:#9db4ff;--pos:#4f8df0;--neg:#e8574d;--mid:#34313f;--shadow:#06050a;--code:#0e0c15;
color-scheme:dark}}
*{box-sizing:border-box}
html{scroll-behavior:smooth;-webkit-text-size-adjust:100%}
@media (prefers-reduced-motion:reduce){html{scroll-behavior:auto}}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.55 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;
background-image:radial-gradient(color-mix(in srgb,var(--ink) 7%,transparent) 1px,transparent 1.5px);background-size:16px 16px}
a{color:var(--link)}
code,pre,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:.88em}
:not(pre)>code{background:var(--soft);padding:.08em .35em;border-radius:4px;overflow-wrap:anywhere}
h1,h2,h3{line-height:1.2}
h3{margin:0 0 .6em;font-size:1.08rem}
h3 small,.sub-h small{font-weight:400;color:var(--muted);font-size:.8em}
.sr{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap}
.muted{color:var(--muted)}.small{font-size:.86rem}
.wrap{max-width:1160px;margin:0 auto;padding:0 16px}
.defs{position:absolute;width:0;height:0;overflow:hidden}
.px{display:block;image-rendering:pixelated;overflow:visible}
.anim .fr{visibility:hidden}.anim .fr0{visibility:visible}
@media (prefers-reduced-motion:reduce){.anim .fr{animation:none!important}}
/* nav */
nav.top{position:sticky;top:0;z-index:20;background:color-mix(in srgb,var(--bg) 90%,transparent);
backdrop-filter:blur(8px);-webkit-backdrop-filter:blur(8px);border-bottom:2px solid var(--line)}
nav.top .wrap{display:flex;align-items:center;gap:4px;overflow-x:auto;scrollbar-width:none;padding-top:6px;padding-bottom:6px}
nav.top .wrap::-webkit-scrollbar{display:none}
nav.top a{white-space:nowrap;text-decoration:none;color:var(--ink);font-weight:600;font-size:.9rem;padding:5px 10px;border-radius:6px}
nav.top a:hover,nav.top a:focus-visible{background:var(--soft)}
nav.top a.brand{display:flex;align-items:center;gap:6px;margin-right:6px}
nav.top a.brand .px{width:28px;height:28px}
nav.top a.gh{margin-left:auto}
/* hero */
.hero{padding:28px 0 20px}
.hero h1{margin:6px 0 4px}
.logo{width:min(100%,620px);height:auto;display:block}
.tagline{font-size:clamp(1.2rem,3.2vw,1.6rem);font-weight:700;margin:.4em 0 .2em}
.sub{max-width:720px;color:var(--muted);margin:0 0 10px}
.hero-row{display:grid;grid-template-columns:repeat(6,1fr);gap:8px;margin:14px 0 18px}
.hero-mon{margin:0;text-align:center}
.hero-mon .px{width:100%;max-width:128px;margin:0 auto;transition:transform .15s}
.hero-mon:hover .px{transform:translateY(-6px) scale(1.05)}
.hero-mon figcaption{margin-top:2px}
@media (max-width:640px){.hero-row{grid-template-columns:repeat(3,1fr)}}
.hero-grid{display:grid;grid-template-columns:1.25fr 1fr;gap:18px}
@media (max-width:820px){.hero-grid{grid-template-columns:1fr}}
.steps-mini{padding-left:1.3em;margin:.2em 0 .6em}.steps-mini li{margin:.15em 0}
/* cards */
.card{background:var(--panel);border:2px solid var(--line);border-radius:10px;box-shadow:4px 4px 0 var(--shadow);min-width:0}
.pad{padding:16px}
.card p:first-child{margin-top:0}
.chip{display:inline-flex;align-items:center;gap:3px;background:var(--el);color:#1c1a28;font-weight:700;font-size:.72rem;
padding:1px 8px;border-radius:999px;text-transform:uppercase;letter-spacing:.02em;white-space:nowrap;
border:1.5px solid color-mix(in srgb,#1c1a28 55%,var(--el))}
.code{position:relative;margin:.5em 0}
.code pre{background:var(--code);color:var(--code-ink);padding:12px 14px;border-radius:8px;overflow-x:auto;margin:0;
border:2px solid var(--line);white-space:pre-wrap;overflow-wrap:anywhere}
.code .copy+pre,.code pre{padding-right:56px}
.copy{position:absolute;top:6px;right:6px;font:600 .72rem system-ui,sans-serif;background:var(--accent);color:#1c1a28;
border:2px solid #1c1a28;border-radius:5px;padding:2px 7px;cursor:pointer}
/* tabs */
.tabs{position:relative}
.tab-in{position:absolute;opacity:0;pointer-events:none}
.tablist{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}
.tab{cursor:pointer;font-weight:700;font-size:.9rem;padding:5px 12px;border:2px solid var(--line);border-radius:7px;
background:var(--panel);display:inline-flex;align-items:center;gap:6px;transition:transform .1s}
.tab:hover{background:var(--soft)}
.panel{display:none}
.species-tabs .tablist{position:sticky;top:46px;z-index:5;background:var(--bg);padding:8px 0;margin:0 0 12px}
.tabimg{width:30px;height:30px}
/* sections */
.sec{padding:34px 0 26px;scroll-margin-top:50px}
.sec h2{font-size:clamp(1.5rem,4vw,2rem);margin:0 0 .25em;display:flex;align-items:center;gap:.4em}
.h2i{display:inline-grid;place-items:center;width:1.6em;height:1.6em;background:var(--accent);border:2px solid var(--line);
border-radius:8px;font-size:.8em;box-shadow:3px 3px 0 var(--shadow)}
.lead{max-width:780px;color:var(--muted);margin:0 0 18px}
.sub-h{margin:26px 0 8px}
.grid3{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:18px}
.two{display:grid;grid-template-columns:1fr 1fr;gap:18px;margin-bottom:18px}
.two>*{min-width:0}
@media (max-width:900px){.two{grid-template-columns:1fr}}
.stack-col{display:grid;gap:18px;align-content:start}
.scroll{overflow-x:auto}
/* starters */
.mon{display:flex;flex-direction:column;overflow:hidden}
.mon-art{background:linear-gradient(color-mix(in srgb,var(--el) 30%,var(--panel)),color-mix(in srgb,var(--el) 55%,var(--panel)));
border-bottom:2px solid var(--line);padding:6px 0}
.mon-art .px{width:144px;height:144px;margin:0 auto}
.mon-body{padding:12px 16px 14px}
.mon h3{display:flex;justify-content:space-between;align-items:center;gap:8px;font-size:1.25rem}
.mon-body>p{margin:.3em 0 .7em}
.stats{display:grid;gap:3px;margin-bottom:8px}
.stat{display:grid;grid-template-columns:34px 1fr 32px 44px;align-items:center;gap:8px;font-size:.8rem}
.stat span{font-weight:700}.stat b{text-align:right}.stat em{font-style:normal;text-align:right;color:var(--muted)}
.stat.head{font-size:.72rem}
.bar{height:10px;background:var(--soft);border-radius:5px;overflow:hidden;border:1.5px solid var(--edge)}
.bar i{display:block;height:100%;background:var(--el)}
.mu{margin:.25em 0;font-size:.85rem;display:flex;gap:5px;align-items:center;flex-wrap:wrap}.mu>span:first-child{width:74px;white-space:nowrap;color:var(--muted)}
/* heatmaps */
table{border-collapse:collapse}
.heat{border-collapse:separate;border-spacing:3px;font-variant-numeric:tabular-nums;margin:0 auto}
.heat caption{caption-side:bottom;font-size:.8rem;color:var(--muted);padding-top:6px}
.heat td{width:46px;height:38px;text-align:center;border-radius:5px;font-weight:700;font-size:.85rem;color:var(--ink);cursor:default}
.heat td.lt{color:#fff}
.heat th{font-size:.8rem;font-weight:700;padding:2px 6px;white-space:nowrap}
.heat th[scope=row]{text-align:left}
.heat td.mirror{background:repeating-linear-gradient(45deg,var(--soft) 0 4px,transparent 4px 8px);color:var(--muted)}
.heat .hdr{display:flex;flex-direction:column;align-items:center;line-height:1.1}
.heat .hdr small{font-size:.68rem;font-weight:600;color:var(--muted)}
.wins{margin-bottom:10px}
.type-wrap{display:grid;grid-template-columns:auto 1fr;gap:22px;align-items:start}
@media (max-width:900px){.type-wrap{grid-template-columns:1fr}}
.types td{width:44px}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;margin-top:12px;font-size:.84rem}
.legend.sm{font-size:.78rem;margin:6px 0 16px}
.lg{display:inline-flex;align-items:center;gap:6px}
.lg i{width:16px;height:16px;border-radius:4px;display:inline-block;border:1px solid var(--edge)}
.callout{display:grid;grid-template-columns:auto 1fr;gap:14px;align-items:center}
.callout .vs{display:flex;align-items:center;gap:2px}
.callout .vs .px{width:72px;height:72px}
.callout .vs .px:last-child{transform:scaleX(-1)}
.vs-arrow{font-size:1.3rem}
.callout .big{font-size:1.25rem;margin:0 0 .3em}.callout .big b{color:var(--neg)}
@media (max-width:520px){.callout{grid-template-columns:1fr}}
/* skill trees */
.tree{display:grid;gap:22px 16px}
.start-strip{display:flex;flex-wrap:wrap;gap:8px 16px;align-items:center;background:var(--soft);border-radius:8px;padding:8px 12px;font-size:.85rem}
.start-strip>span{display:inline-flex;gap:6px;align-items:center}
.bhead{display:flex;flex-direction:column;border-bottom:3px solid var(--line);padding-bottom:4px}
.bhead b{font-size:1.05rem}.bhead span{font-size:.78rem;color:var(--muted)}
.node{position:relative;background:var(--panel);border:2px solid var(--line);border-left:6px solid var(--el);border-radius:9px;
padding:10px 12px;box-shadow:3px 3px 0 var(--shadow);font-size:.88rem}
.node.chain::before{content:"";position:absolute;left:50%;top:-24px;height:22px;border-left:3px dotted var(--muted)}
.nh{display:flex;align-items:center;gap:6px}.nh b{font-size:1rem}
.kind{margin-left:auto;font-size:.68rem;text-transform:uppercase;font-weight:700;letter-spacing:.05em;border:1.5px solid var(--edge);
border-radius:4px;padding:0 5px;color:var(--muted)}
.k-passive{border-style:solid;background:color-mix(in srgb,var(--el) 8%,var(--panel))}
.nums{display:flex;gap:10px;align-items:center;margin:4px 0;font-size:.78rem;flex-wrap:wrap}
.fx{margin:.35em 0;font-weight:600}
.fl{margin:.35em 0;font-style:italic;color:var(--muted)}
.req{margin:.45em 0 0;padding:5px 8px;background:var(--soft);border-radius:6px;font-size:.8rem}
.req b{font-size:.72rem;color:var(--link)}
.hint{margin:.3em 0;font-weight:600}
.pre{margin:.3em 0;font-size:.8rem;color:var(--muted)}
.mut{display:flex;align-items:center;gap:8px;margin-top:8px;font-size:.78rem;border-top:1.5px dashed var(--edge);padding-top:6px}
.mini{width:56px;height:56px;flex:none}
.tag{font-size:.75rem;font-weight:800;text-transform:uppercase;letter-spacing:.06em;margin-bottom:6px;color:var(--muted)}
.b-capstone{border-color:#d9a400;border-left-color:var(--el);box-shadow:3px 3px 0 #d9a400}
.b-secret{border-style:dashed;background:repeating-linear-gradient(-45deg,var(--panel) 0 10px,color-mix(in srgb,#d63fa8 6%,var(--panel)) 10px 20px)}
.d-only{display:none}
@media (min-width:960px){
 .tree{grid-template-columns:repeat(3,1fr)}
 .start-strip{grid-column:1/-1;grid-row:1}
 .d-only{display:block}.m-only{display:none}
 .heads{display:contents}.heads .bhead{grid-row:2;grid-column:var(--c)}
 .tree>.node{grid-column:var(--c);grid-row:var(--r)}
 .join{grid-column:1/3;grid-row:6;height:40px;margin:-22px calc(25% - 4px) 0;border:3px dotted var(--muted);border-top:0;border-radius:0 0 10px 10px}
 .capwrap{grid-column:1/3;grid-row:7;width:min(100%,520px);justify-self:center;position:relative}
 .capwrap::before{content:"";position:absolute;left:50%;top:-24px;height:22px;border-left:3px dotted var(--muted)}
 .secwrap{grid-column:3;grid-row:6/8;align-self:end}
}
/* levels */
.formula{background:var(--soft);padding:8px 12px;border-radius:8px;line-height:1.8}
.chart{width:100%;height:auto;display:block;font-family:system-ui,sans-serif}
.chart .gl{stroke:var(--edge);stroke-width:1}.chart .gl.mid{stroke:var(--muted);stroke-dasharray:4 4}
.chart .tk{fill:var(--muted);font-size:13px}
.chart .ln{fill:none;stroke:var(--link);stroke-width:2.5;stroke-linejoin:round}
.chart .hit{fill:transparent}.chart .hit:hover{fill:var(--link)}
.chart .mk{fill:var(--accent);stroke:var(--ink);stroke-width:2}
.chart .mn{fill:#1c1a28;font-size:12px;font-weight:800}
.mlegend{list-style:none;padding:0;margin:8px 0;display:flex;flex-wrap:wrap;gap:4px 16px;font-size:.84rem}
.mlegend li{display:flex;align-items:center;gap:6px}
.mnum{display:inline-grid;place-items:center;width:20px;height:20px;border-radius:50%;background:var(--accent);color:#1c1a28;
border:2px solid var(--ink);font-size:.72rem;font-weight:800}
.heatcard{margin-bottom:18px}.heats{display:flex;flex-wrap:wrap;gap:8px 28px;justify-content:center}
.chart .ml{fill:var(--ink);font-size:13px;font-weight:700;paint-order:stroke;stroke:var(--panel);stroke-width:4px}
.tbl{width:100%;font-size:.88rem;font-variant-numeric:tabular-nums}
.tbl caption{text-align:left;font-size:.8rem;color:var(--muted);padding-bottom:4px}
.tbl th,.tbl td{padding:6px 8px;border-bottom:1.5px solid var(--edge);text-align:right;white-space:nowrap}
.tbl th:first-child{text-align:left}
.tbl thead th{font-size:.78rem;vertical-align:bottom}
.tbl small{font-weight:400;color:var(--muted)}
.tbl.sm{font-size:.82rem}.tbl.sm th,.tbl.sm td{padding:4px 6px}
/* battle stats */
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}
.tiles.wide{margin-bottom:18px}
.tile{background:var(--panel);border:2px solid var(--line);border-radius:10px;padding:10px 14px;box-shadow:3px 3px 0 var(--shadow)}
.tile b{display:block;font-size:1.7rem;line-height:1.1;font-variant-numeric:tabular-nums}
.tile span{font-size:.8rem;color:var(--muted)}
.rally .tiles{grid-template-columns:repeat(auto-fit,minmax(120px,1fr))}
.hbars{position:relative;display:grid;gap:6px}
.hb{display:grid;grid-template-columns:minmax(90px,38%) 1fr 52px;gap:8px;align-items:center;font-size:.84rem}
.hl{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.hl small{color:var(--muted)}
.ht{height:16px;background:var(--soft);border-radius:0 4px 4px 0;position:relative}
.ht i{display:block;height:100%;border-radius:0 4px 4px 0;border:1.5px solid color-mix(in srgb,#1c1a28 45%,transparent);border-left:0}
.hb b{text-align:right;font-variant-numeric:tabular-nums}
.ref{display:none}
.effrow{display:grid;grid-template-columns:48px 1fr;gap:8px;align-items:center;margin-top:10px}
.effl{font-weight:700;font-size:.85rem}
.stack{display:flex;height:30px;border-radius:6px;overflow:hidden;gap:2px}
.seg{display:grid;place-items:center;font-size:.75rem;font-weight:700;min-width:3px;color:var(--ink)}
.seg.lt{color:#fff}
.dotc{display:inline-block;width:10px;height:10px;border-radius:50%;background:var(--el);margin-right:6px;border:1.5px solid var(--line)}
.use h3{margin-bottom:.3em}
/* replay */
.replay{margin:0}
.replay iframe{width:100%;max-width:980px;display:block;margin:0 auto;border:2px solid var(--line);border-radius:10px;
box-shadow:4px 4px 0 var(--shadow);background:#14121d;height:calc(min(100vw - 36px,980px) * .656 + 112px)}
.replay figcaption{max-width:980px;margin:12px auto 0;font-size:.88rem;color:var(--muted)}
.pbp{max-width:980px;margin:16px auto 0;padding:10px 16px}
.pbp summary{cursor:pointer;font-weight:700}
.pbp ol{list-style:none;padding:0;margin:10px 0 0;font-size:.88rem}
.pbp li{display:grid;grid-template-columns:36px 1fr;gap:6px;padding:3px 0;border-bottom:1px dashed var(--edge)}
.pbp .rd{font-weight:800;color:var(--muted)}
.pbp li.intro,.pbp li.end,.pbp li.faint{font-weight:700}
.pbp li.hopeless{color:var(--neg)}
/* cosmetics */
.flow .quote{font-size:1.1rem;font-style:italic;font-weight:600}
.steps3{display:flex;align-items:flex-start;gap:8px;flex-wrap:wrap;justify-content:center;margin:10px 0}
.steps3 figure{margin:0;text-align:center;width:150px}
.steps3 .px{width:128px;height:128px;margin:0 auto;background:var(--soft);border-radius:10px}
.steps3 figcaption{font-size:.8rem;font-weight:600}
.arr{font-size:1.6rem;font-weight:800;color:var(--muted);margin-top:46px}
@media (max-width:560px){.steps3{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.arr{display:none}
.steps3 figure{width:auto}.steps3 .px{width:100%;height:auto}}
@media (max-width:640px){.replay iframe{height:calc(100vw * .656 + 150px)}}
@media (max-width:520px){.heat{border-spacing:2px}.heat td{width:auto;min-width:31px;height:32px;font-size:.68rem}
.heat th{font-size:.7rem;padding:2px 3px}}
@media (max-width:560px){.chart .tk{font-size:19px}.chart .ml{font-size:19px}.chart .mk{r:7}}
.gallery{display:grid;grid-template-columns:repeat(auto-fill,minmax(104px,1fr));gap:10px}
.cell{margin:0;background:var(--panel);border:2px solid var(--line);border-radius:9px;padding:6px;text-align:center;font-size:.8rem;font-weight:700}
.cell .px{width:88px;height:88px;margin:0 auto}
.cell.face .px{height:auto;margin:10px auto 6px}
.req .hn{font-size:.8rem;color:inherit}
.cell small{display:block;font-weight:400;color:var(--muted);font-size:.72rem;line-height:1.25}
/* arena */
.popup{border:2px solid var(--line);border-radius:10px;overflow:hidden;margin:10px 0;background:var(--soft)}
.popup-h{background:var(--accent);color:#1c1a28;font-weight:800;padding:6px 10px;border-bottom:2px solid var(--line)}
.popup p{margin:8px 10px;font-style:italic}
.popup-b{display:flex;gap:6px;padding:0 10px 10px;flex-wrap:wrap}
.popup-b span{border:2px solid var(--line);border-radius:6px;padding:2px 10px;font-weight:700;font-size:.85rem;background:var(--panel)}
.popup-b span:first-child{background:#5cc46b;color:#1c1a28}
.badges{display:flex;gap:8px;align-items:center;margin-top:10px}
.badges p{margin:0}
.cr{margin-top:18px}
.lanes{list-style:none;padding:0;margin:0;display:grid;gap:10px;position:relative}
.lanes li{display:grid;grid-template-columns:96px 1fr;gap:4px 12px;align-items:start;max-width:78%;
border:2px solid var(--line);border-radius:10px;padding:10px 12px;background:var(--panel);box-shadow:3px 3px 0 var(--shadow)}
.lanes li>div{grid-column:2}
.lanes .who{grid-row:1/3;font-size:.72rem;font-weight:800;text-transform:uppercase;letter-spacing:.05em;color:var(--muted);padding-top:2px}
.lanes li b{font-size:1rem}
.lane-a{justify-self:start;border-left:8px solid #ff7a2f!important}
.lane-b{justify-self:end;border-right:8px solid #3d9be9!important}
.lane-x{justify-self:center;border-top:6px solid var(--accent)!important}
@media (max-width:640px){.lanes li{max-width:100%;grid-template-columns:1fr}.lanes li>div,.lanes .who{grid-column:1;grid-row:auto}}
.fuzzy{display:flex;gap:10px;align-items:center;margin-top:8px;padding:8px;box-shadow:none;font-size:.85rem}
.fuzzy .px{width:56px;height:56px;filter:blur(1.4px) saturate(.7)}
footer{border-top:2px solid var(--line);margin-top:30px;padding:22px 0 40px;font-size:.9rem;color:var(--muted)}
footer .wrap{display:flex;gap:16px;flex-wrap:wrap;align-items:center;justify-content:space-between}
footer .px{width:40px;height:40px}
"""

JS = r"""
document.querySelectorAll('.copy').forEach(function(b){b.addEventListener('click',function(){
 var t=b.getAttribute('data-copy');(navigator.clipboard?navigator.clipboard.writeText(t):Promise.reject()).then(
 function(){b.textContent='copied!';setTimeout(function(){b.textContent='copy'},1400)},function(){b.textContent='select + copy'})})});
"""


# ---- assembly ---------------------------------------------------------------


def build() -> str:
    doc = content.__doc__ or ""
    if "~90k output / ~9M input" not in doc:
        raise SystemExit("content.py heavy-user numbers changed; update HEAVY_OUT/HEAVY_IN in scripts/build_site.py")
    rd = Readme(README.read_text(encoding="utf-8"))
    art = Art()
    css: List[str] = [CSS, anim_css()]
    stats = {lvl: run_level(lvl) for lvl in STAT_LEVELS}
    gap = run_gap()
    sample = pick_sample_battle()

    parts = [
        hero(art, rd, css),
        starters_section(art),
        type_chart_section(art),
        skills_section(art, css),
        levels_section(),
        battles_section(stats, gap),
        replay_section(art, sample),
        cosmetics_section(art, rd),
        arena_section(art, rd),
    ]
    nav_links = [("starters", "Starters"), ("types", "Types"), ("skills", "Skills"), ("levels", "Levels"),
                 ("battles", "Battle stats"), ("replay", "Replay"), ("looks", "Cosmetics"), ("arena", "Arena")]
    brand = art.img("emberkit", sprites.default_appearance("emberkit"), "")
    nav = ('<nav class="top" aria-label="Sections"><div class="wrap">'
           f'<a class="brand" href="#top">{brand}Promptlings</a>'
           + "".join(f'<a href="#{k}">{v}</a>' for k, v in nav_links)
           + f'<a class="gh" href="{REPO}">GitHub ↗</a></div></nav>')
    footer_art = "".join(art.img(sp.id, sprites.default_appearance(sp.id), sp.name) for sp in SPECIES)
    footer = f"""<footer><div class="wrap"><div><b>Promptlings</b> · MIT licensed ·
<a href="{REPO}">github.com/andizimmerer/promptlings</a><br>
<span class="small">This page is generated from the code by <code>scripts/build_site.py</code>; every number on it
comes from the game itself.</span></div><div style="display:flex;gap:4px">{footer_art}</div></div></footer>"""
    body = "".join(parts)
    desc = ("Pixel-art companion creatures for Claude Code and Codex that grow with your token usage, "
            "unlock skills by model, and battle your coworkers.")
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light dark">
<title>Promptlings · pixel pets for Claude Code &amp; Codex</title>
<meta name="description" content="{esc(desc)}">
<style>{"".join(css)}</style>
</head>
<body>
{nav}
<main>{body}</main>
{footer}
{art.defs()}
<script>{JS}</script>
</body>
</html>
"""


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 if docs/index.html is out of date")
    ap.add_argument("--out", default=str(OUT))
    args = ap.parse_args(argv)
    t0 = time.time()
    page = build()
    out = Path(args.out)
    if args.check:
        current = out.read_text(encoding="utf-8") if out.exists() else ""
        if current != page:
            print(f"{out} is out of date: run python3 scripts/build_site.py", file=sys.stderr)
            return 1
        print(f"{out} is up to date ({time.time() - t0:.1f}s)")
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    print(f"wrote {out} ({len(page.encode('utf-8')) / 1024:.0f} KB in {time.time() - t0:.1f}s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
