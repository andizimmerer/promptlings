"""``promptlings`` command line interface.

Each subcommand handler takes the parsed ``args`` and returns an exit code.
``main`` scans usage before dispatching and exposes the ledger as
``args.ledger`` (subcommands registered by ``cli_arena`` get it too).
"""

from __future__ import annotations

import argparse
import html
import importlib
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path
from types import ModuleType
from typing import Callable, Optional, Sequence

from promptlings import content, describe, elements, hooks, interactive, state, usage
from promptlings.paths import home

BRANCHES = (("start", "Starter moves"), ("power", "Power"), ("endurance", "Endurance"),
            ("mastery", "Mastery"), ("capstone", "Capstone"), ("secret", "Secret"))
_SHORT_FAMILY = {"any": "Any model", "claude": "Claude", "openai": "OpenAI/Codex", "codex": "Codex"}
_METRIC_LABEL = {"cache_read": "cache reads", "active_days": "active days"}
_NOT_HATCHED = ("No Promptling yet! Run `promptlings` in a terminal to hatch one (guided), "
                "or ask your agent to \"hatch my promptling\".")


# ---- formatting helpers --------------------------------------------------


def fmt_tokens(n: int) -> str:
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "k")):
        if n >= size:
            value = n / size
            precise = value < 10 or (value < 100 and suffix != "k")
            return f"{value:.1f}{suffix}" if precise else f"{value:.0f}{suffix}"
    return str(n)


def bar(pct: int, width: int = 8) -> str:
    filled = max(0, min(width, round(width * pct / 100)))
    return "▓" * filled + "░" * (width - filled)


def cond_label(family: str, metric: str) -> str:
    fam = _SHORT_FAMILY.get(family, family.capitalize())
    return f"{fam} {_METRIC_LABEL.get(metric, metric)}"


def cond_text(c: dict) -> str:
    """``Opus output 412k/1.0M  ▓▓▓▓░░░░ 41%``"""
    return (f"{cond_label(c['family'], c['metric'])} {fmt_tokens(c['have'])}/{fmt_tokens(c['need'])}"
            f"  {bar(c['pct'])} {c['pct']}%")


def emoji_for(element: str) -> str:
    return elements.ELEMENT_EMOJI.get(element, "")


def _skill_name(skill_id: str) -> str:
    return content.all_skills()[skill_id].name


# ---- commands ------------------------------------------------------------


def _need_creature(fn: Callable[[argparse.Namespace, dict], int]) -> Callable[[argparse.Namespace], int]:
    """Wrap a handler that needs a hatched creature; it receives ``(args, st)``."""
    def wrapper(args: argparse.Namespace) -> int:
        st = state.load()
        if st is None:
            print(_NOT_HATCHED)
            return 1
        return fn(args, st)
    return wrapper


def status_data(st: dict, ledger: dict) -> dict:
    sp = state.species_of(st)
    xp = state.xp(st, ledger)
    lvl = state.level_for_xp(xp)
    nxt = state.next_unlock(st, ledger)
    return {
        "name": st["name"], "species": sp.id, "species_name": sp.name, "element": sp.element,
        "trainer": st["handle"], "level": lvl, "xp": xp,
        "xp_next": state.xp_for_level(lvl + 1) if lvl < state.MAX_LEVEL else None,
        "stats": state.stats(st, ledger), "form": st.get("form", 0),
        "record": st.get("record", {}), "unlocked": list(st["unlocked"]),
        "skill_total": len(sp.skills), "loadout": [s.id for s in state.loadout(st)],
        "next_unlock": nxt, "hatched": st["hatched"],
        "counting_since": state.window_start(st).isoformat(),
        "appearance": state.appearance(st),
    }


@_need_creature
def cmd_status(args: argparse.Namespace, st: dict) -> int:
    d = status_data(st, args.ledger)
    if args.json:
        print(json.dumps(d, indent=2, ensure_ascii=False))
        return 0
    lo, hi = state.xp_for_level(d["level"]), d["xp_next"]
    pct = 100 if hi is None else int(100 * (d["xp"] - lo) / max(1, hi - lo))
    s, rec = d["stats"], d["record"]
    print(f"{emoji_for(d['element'])} {d['name']} the {d['species_name']}  (trainer {d['trainer']})")
    print(f"Lv {d['level']}  {bar(pct)} {pct}% to Lv {d['level'] + 1}   XP {fmt_tokens(d['xp'])}")
    print(f"HP {s['hp']}  ATK {s['atk']}  DEF {s['def']}  SPD {s['spd']}   form {d['form']:+d}")
    print(f"Record {rec.get('wins', 0)}W-{rec.get('losses', 0)}L (streak {rec.get('streak', 0)})"
          f"   Skills {len(d['unlocked'])}/{d['skill_total']} unlocked")
    print("Loadout: " + ", ".join(_skill_name(i) for i in d["loadout"]))
    nxt = d["next_unlock"]
    if nxt:
        print(f"Next unlock: {nxt['name']} - " + "; ".join(cond_text(c) for c in nxt["best"]))
    print(f"Counting usage since {d['counting_since']} (hatched {d['hatched']}, "
          f"{state.NEST_EGG_DAYS}-day nest egg)")
    return 0


def cmd_species(args: argparse.Namespace) -> int:
    if args.emoji and (emoji_mod := _renderer("emoji")):
        starters = list(content.SPECIES.values())
        print(emoji_mod.gallery([(f"{i} {sp.name}", _default_look(sp)) for i, sp in enumerate(starters, 1)]))
        print()
    for i, sp in enumerate(content.SPECIES.values(), 1):
        b = sp.base
        print(f"{i} {emoji_for(sp.element)} {sp.id:<9} {sp.name} ({sp.element}) - {sp.blurb}")
        print(f"   HP {b['hp']}  ATK {b['atk']}  DEF {b['def']}  SPD {b['spd']}\n")
    return 0


def _default_look(sp: content.Species) -> dict:
    return {"species": sp.id, "palette": dict(sp.palette), "eyes": state.DEFAULT_EYES,
            "accessories": [], "mutations": [], "badges": [], "description": "", "paint": {}}


def cmd_hatch(args: argparse.Namespace) -> int:
    old = state.load()
    if old is not None:
        print(f"You already have {old['name']} the {state.species_of(old).name}. "
              "`promptlings reset` releases it so you can hatch a new one.")
        return 1
    if not args.species or not args.name:
        if interactive.is_interactive():
            return interactive.wizard(args.ledger)
        print("Usage: promptlings hatch <species> --name <name>  (or run `promptlings` in a terminal "
              "for the guided version)")
        return 1
    try:
        st = state.hatch(args.species.lower(), args.name)
    except ValueError as e:
        print(f"Can't hatch: {e}")
        return 1
    sp = state.species_of(st)
    lvl = state.level(st, args.ledger)
    boost = f" thanks to the {state.NEST_EGG_DAYS}-day nest egg of recent usage" if lvl > 1 else ""
    print(f"{emoji_for(sp.element)} The egg cracks... {st['name']} the {sp.name} hatched! It is Lv {lvl}{boost}.")
    print("Customize its look with `promptlings customize \"<description>\"`, "
          "then `promptlings seal` to make it final.")
    ready = state.ready_skills(st, args.ledger)
    if ready:
        print(f"✨ Your recent usage already earned {len(ready)} upgrade{'s' if len(ready) > 1 else ''}: "
              "pick what to learn with `promptlings learn`.")
    return 0


@_need_creature
def cmd_seal(args: argparse.Namespace, st: dict) -> int:
    state.seal(st)
    print(f"{st['name']}'s look is final. Welcome to Promptlings!")
    ready = state.ready_skills(st, args.ledger)
    if ready:
        print(f"✨ The last {state.NEST_EGG_DAYS} days of prompting already earned {len(ready)} "
              f"upgrade{'s' if len(ready) > 1 else ''}. The user picks which to learn:")
        for skill in ready:
            print(f"  promptlings learn {skill.id.split('.')[-1]:<16} {skill_line(skill)}")
    return 0


def cmd_reset(args: argparse.Namespace) -> int:
    st = state.load()
    if st is None:
        print("Nothing to reset: no Promptling yet.")
        return 0
    warning = (f"This releases {st['name']} the {state.species_of(st).name} for good (level, skills, "
               "record). Token history is kept.")
    if not args.yes:
        if not interactive.is_interactive():
            print(f"{warning} Re-run with --yes to confirm.")
            return 1
        print(warning)
        if not interactive.confirm(f"Really say goodbye to {st['name']}?"):
            print(f"{st['name']} stays. Phew.")
            return 1
    state.reset()
    hooks.allow_onboarding()
    print(f"{st['name']} waves goodbye. A new egg is waiting: run `promptlings` (or ask your agent) to hatch it.")
    return 0


def cmd_link(args: argparse.Namespace) -> int:
    return interactive.link_cli()


def cmd_onboarding(args: argparse.Namespace) -> int:
    if args.never:
        hooks.decline_onboarding()
        print("OK, Promptlings won't offer onboarding again. `promptlings reset` brings the offer back.")
        return 0
    st = state.load()
    print("not started" if st is None else ("in progress" if not state.is_sealed(st) else "done"))
    return 0


@_need_creature
def cmd_customize(args: argparse.Namespace, st: dict) -> int:
    words = describe.interpret(args.description) if args.description else describe.Interpretation()
    colors = {**words.colors, **{k: v for k, v in (("primary", args.primary), ("secondary", args.secondary),
                                                   ("accent", args.accent), ("eyes", args.eyes_color)) if v}}
    try:
        paint: dict = {}
        for spec in args.paint or []:
            paint.update(describe.parse_paint(spec))
        state.customize(st, name=args.name or words.name, primary=colors.get("primary"),
                        secondary=colors.get("secondary"), accent=colors.get("accent"),
                        eyes_color=colors.get("eyes"), eyes=args.eyes or words.eyes,
                        add=[*words.accessories, *(args.add or [])], remove=args.remove or [],
                        reset=args.reset, description=args.description, paint=paint,
                        clear_paint=args.clear_paint)
    except ValueError as e:
        print(f"Can't customize: {e}")
        return 1
    if args.description:
        print(f"Description saved: \"{st['description']}\"")
        print(f"Applied from it: {', '.join(words.applied()) or 'nothing preset-shaped'}")
        if words.leftover:
            print(f"Not covered by presets: \"{words.leftover}\" -> paint it: run "
                  "`promptlings show --format grid`, then `promptlings customize --paint \"x,y=#rrggbb ...\"`")
    look = state.appearance(st)
    pal = look["palette"]
    print(f"{st['name']}: primary {pal['primary']}, secondary {pal['secondary']}, "
          f"accent {pal['accent']}, eyes {look['eyes']} {pal['eyes']}, "
          f"accessories: {', '.join(look['accessories']) or 'none'}, painted pixels: {len(look['paint'])}")
    print(f"Accessories: {', '.join(content.ACCESSORIES)} · Eyes: {', '.join(content.EYE_STYLES)}")
    return 0


def _renderer(name: str) -> Optional[ModuleType]:
    try:
        return importlib.import_module(f"promptlings.render.{name}")
    except ImportError:
        print(f"(The {name} renderer isn't available in this install yet.)")
        return None


def _show_target(args: argparse.Namespace) -> Optional[tuple[dict, dict]]:
    """(appearance, info) for either ``--species`` or the hatched creature."""
    if args.species:
        sp = content.SPECIES.get(args.species.lower())
        if sp is None:
            print(f"Unknown species {args.species!r}; see `promptlings species`.")
            return None
        look = {"species": sp.id, "palette": dict(sp.palette), "eyes": state.DEFAULT_EYES,
                "accessories": [], "mutations": [], "badges": [], "description": "", "paint": {}}
        info = {"name": sp.name, "species": sp.name, "level": 1, "element": sp.element,
                "record": {"wins": 0, "losses": 0}, "skills": [s.name for s in sp.skills if not s.requires]}
        return look, info
    st = state.load()
    if st is None:
        print(_NOT_HATCHED)
        return None
    sp = state.species_of(st)
    info = {"name": st["name"], "species": sp.name, "level": state.level(st, args.ledger),
            "element": sp.element, "record": st.get("record", {}),
            "skills": [s.name for s in state.loadout(st)]}
    return state.appearance(st), info


def _card_path(name: str, ext: str) -> Path:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "card"
    return home() / "cards" / f"{slug}.{ext}"


def cmd_show(args: argparse.Namespace) -> int:
    target = _show_target(args)
    if target is None:
        return 1
    look, info = target
    fmt = args.format
    if fmt == "auto":
        fmt = "blocks" if sys.stdout.isatty() else "emoji"
    mod = _renderer("svg" if fmt in ("svg", "html") else fmt)
    if mod is None:
        return 1
    if fmt in ("ansi", "emoji", "grid", "blocks"):
        art = mod.render(look, color=sys.stdout.isatty()) if fmt == "blocks" else mod.render(look)
        caption = f"{emoji_for(info['element'])} {info['name']} · Lv {info['level']} {info['species']}"
        text = f"{art}\n{caption}"
        if args.out:
            Path(args.out).write_text(text + "\n", encoding="utf-8")
            print(args.out)
        else:
            print(text)
        return 0
    svg = mod.card(look, info)
    body = svg if fmt == "svg" else (
        f"<!doctype html><html><head><meta charset='utf-8'><title>{html.escape(info['name'])}</title></head>"
        f"<body style='margin:0;display:grid;place-items:center;min-height:100vh;background:#1b1d24'>"
        f"{svg}</body></html>")
    out = Path(args.out) if args.out else _card_path(info["name"], fmt)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(body, encoding="utf-8")
    print(out)
    return 0


def _tree_lines(p: dict) -> list[str]:
    if p["secret"] and not p["unlocked"]:
        hints = sorted({cond_label(c["family"], c["metric"]) for c in p["best"]})
        return [f"  ? ???  (hint: something about {' and '.join(hints)})"]
    mark = "✔" if p["unlocked"] else "★" if p["ready"] else "○"
    tier = f"T{p['tier']}" if p["tier"] else "  "
    mut = f"  (+ {p['mutation'].replace('_', ' ')})" if p["mutation"] else ""
    lines = [f"  {mark} {p['name']:<16} {tier} {emoji_for(p['element'])} {p['kind']}{mut}"]
    if p["unlocked"]:
        return lines
    if p["ready"]:
        lines.append(f"      READY! learn it: promptlings learn {p['id'].split('.')[-1]}")
        return lines
    if not p["prereqs_met"]:
        lines.append("      needs " + " + ".join(_skill_name(i) for i in p["prereqs"]))
    lines += [f"      {cond_text(c)}" for c in p["best"]]
    if p["alternatives"] > 1:
        others = p["alternatives"] - 1
        lines.append(f"      (or {others} other path{'s' if others > 1 else ''})")
    return lines


@_need_creature
def cmd_tree(args: argparse.Namespace, st: dict) -> int:
    prog = state.progress(st, args.ledger)
    if args.json:
        print(json.dumps(prog, indent=2, ensure_ascii=False))
        return 0
    sp = state.species_of(st)
    print(f"{emoji_for(sp.element)} {st['name']}'s skill tree ({sp.name})")
    for branch, title in BRANCHES:
        nodes = [p for p in prog if p["branch"] == branch]
        if nodes:
            print(f"\n{title.upper()}")
            for p in nodes:
                print("\n".join(_tree_lines(p)))
    return 0


def skill_line(skill: content.Skill) -> str:
    """``🔥 Fire Breath: attack, power 70 (+ flame mane)``, then its flavor."""
    bits = [skill.kind] + ([f"power {skill.power}"] if skill.power else [])
    mut = f" (+ {skill.mutation.replace('_', ' ')})" if skill.mutation else ""
    flavor = f" - {skill.flavor}" if skill.flavor else ""
    return f"{emoji_for(skill.element)} {skill.name}: {', '.join(bits)}{mut}{flavor}"


@_need_creature
def cmd_learn(args: argparse.Namespace, st: dict) -> int:
    if not state.is_sealed(st):
        print("Finish hatching first (run `promptlings`), then pick your upgrades.")
        return 1
    if args.skill:
        try:
            skill = state.learn(st, args.ledger, " ".join(args.skill))
        except ValueError as e:
            print(f"Can't learn that: {e}")
            return 1
        print(f"✨ {st['name']} learned {skill.name}!")
        print(f"   {skill_line(skill)}")
        if skill.kind in state.ACTIVE_KINDS:
            equipped = skill in state.loadout(st)
            print("   It's in the battle loadout." if equipped else
                  "   Swap it into the battle loadout with `promptlings loadout`.")
        rest = state.ready_skills(st, args.ledger)
        if rest:
            print(f"{len(rest)} more ready: {', '.join(s.name for s in rest)}")
        return 0
    if interactive.is_interactive():
        return interactive.learn_menu(st, args.ledger)
    ready = state.ready_skills(st, args.ledger)
    if not ready:
        nxt = state.next_unlock(st, args.ledger)
        print("No upgrades ready yet." + (f" Closest: {nxt['name']} ({nxt['pct']}%)." if nxt else ""))
        return 0
    print(f"{st['name']} can learn {len(ready)} skill{'s' if len(ready) > 1 else ''} (you choose):")
    for skill in ready:
        print(f"  promptlings learn {skill.id.split('.')[-1]:<16} {skill_line(skill)}")
    return 0


def cmd_doctor(args: argparse.Namespace) -> int:
    """What Promptlings sees about this environment (for troubleshooting)."""
    import os
    import shutil as _shutil

    from promptlings import remote

    where, why = hooks.surface()
    st = state.load()
    mode, _ = remote.plan("auto")
    lines = [
        f"surface      {where}  ({why})",
        "             ide = art and setup go through the app (link + QR); override: PROMPTLINGS_SURFACE",
        f"hook colors  {'on' if hooks.use_color() else 'off'}",
        f"creature     {st['name'] + (' (sealed)' if state.is_sealed(st) else ' (look not final)') if st else 'none yet'}",
        f"phone route  {mode}  (headless: {remote.headless()})",
        f"data         {home()}",
        f"python       {sys.executable} {sys.version.split()[0]}",
        f"on PATH      {_shutil.which('promptlings') or 'no (run `promptlings link`)'}",
    ]
    keys = ("CLAUDE_CODE_ENTRYPOINT", "CODEX_INTERNAL_ORIGINATOR_OVERRIDE", "TERM_PROGRAM", "PROMPTLINGS_SURFACE",
            *hooks._EXT_HOST_VARS, *hooks._VSCODE_VARS, "SSH_CONNECTION", "CODESPACES", "DISPLAY")
    present = [f"{k}={os.environ[k]}" if k in ("CLAUDE_CODE_ENTRYPOINT", "TERM_PROGRAM", "PROMPTLINGS_SURFACE",
                                               "CODEX_INTERNAL_ORIGINATOR_OVERRIDE") else k
               for k in keys if os.environ.get(k)]
    lines.append(f"env          {', '.join(present) or '(none of the markers)'}")
    from promptlings import painter, sprites

    tool = painter.backend()
    lines.insert(4, f"painter      {tool + ' (' + str(painter.find_cli(tool)) + ')' if tool else 'none found'}"
                    "  (paints free-text details in the app; PROMPTLINGS_PAINTER overrides)")
    print("\n".join(lines))
    if args.paint:
        print(f"\nTest paint with {tool or 'nothing'}: \"a red dot on its belly\" ...", flush=True)
        try:
            pixels = painter.paint(sprites.default_appearance("emberkit"), "a red dot on its belly", tool)
            print(f"OK: {len(pixels)} pixels, e.g. {', '.join(f'{k}={v}' for k, v in list(pixels.items())[:3])}")
        except painter.PaintError as e:
            print(f"FAILED: {e}")
            return 1
    return 0


def cmd_usage(args: argparse.Namespace) -> int:
    since = date.today() - timedelta(days=args.days - 1) if args.days else None
    tot = usage.totals(args.ledger, since)
    if args.json:
        print(json.dumps({"since": since.isoformat() if since else None, "models": tot}, indent=2))
        return 0
    scope = f"last {args.days} days" if args.days else "all time"
    if not tot:
        print(f"No token usage recorded ({scope}).")
        return 0
    print(f"Token usage ({scope})")
    print(f"{'model':<28} {'input':>9} {'output':>9} {'cache rd':>9} {'msgs':>7}")
    rows = sorted(tot.items(), key=lambda kv: kv[1]["output"], reverse=True)
    sums = {k: sum(m[k] for m in tot.values()) for k in usage.METRICS}
    for model, m in rows + [("TOTAL", sums)]:
        print(f"{model:<28} {fmt_tokens(m['input']):>9} {fmt_tokens(m['output']):>9} "
              f"{fmt_tokens(m['cache_read']):>9} {m['messages']:>7}")
    return 0


def cmd_scan(args: argparse.Namespace) -> int:
    s = args.ledger.get("last_scan", {})
    print(f"Scanned {s.get('files', 0)} log files ({s.get('changed', 0)} changed) "
          f"in {s.get('seconds', 0):.2f}s.")
    return 0


@_need_creature
def cmd_loadout(args: argparse.Namespace, st: dict) -> int:
    if args.ids or args.default:
        try:
            state.set_loadout(st, [] if args.default else args.ids)
        except ValueError as e:
            print(f"Can't set loadout: {e}")
            return 1
    current = state.loadout(st)
    print("Loadout: " + ", ".join(f"{s.name} [{s.id.split('.', 1)[1]}]" for s in current))
    actives = [s for s in state.unlocked_skills(st) if s.kind in state.ACTIVE_KINDS]
    print("Unlocked actives:")
    for s in actives:
        mark = "*" if s in current else " "
        print(f" {mark} {s.id.split('.', 1)[1]:<16} {emoji_for(s.element)} {s.kind:<6} "
              f"pw {s.power:<3} acc {s.accuracy}")
    print("Set with: promptlings loadout <id> [<id> ...] (max 4) · reset with --default")
    return 0


def cmd_statusline(args: argparse.Namespace) -> int:
    print(hooks.status_line(state.load(), args.ledger))
    return 0


def cmd_gui(args: argparse.Namespace) -> int:
    from promptlings.gui import launcher

    return launcher.main(args.share, args.port, foreground=args.foreground, open_browser=not args.no_open,
                         as_json=args.json, do_stop=args.stop, quiet=args.quiet)


def remote_modes() -> tuple[str, ...]:
    from promptlings import remote

    return remote.MODES


def cmd_hook(args: argparse.Namespace) -> int:
    return hooks.run(args.event, args.format)


# ---- parser --------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="promptlings", formatter_class=argparse.RawDescriptionHelpFormatter,
        description="Pixel companions that grow with your Claude / Codex token usage.",
        epilog="""examples:
  promptlings                   your creature (or hatch one, guided)
  promptlings learn             pick upgrades your tokens earned
  promptlings tree              skill tree and next unlocks
  promptlings wild              practice battle
  promptlings fight mira        challenge a coworker
  promptlings inbox             answer challenges
  promptlings link              use `promptlings` from any shell""")
    sub = p.add_subparsers(dest="command", metavar="command")

    s = sub.add_parser("status", help="level, stats and next unlock")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("species", help="list the starters")
    s.add_argument("--emoji", action="store_true", help="include a sprite preview of each")
    s.set_defaults(func=cmd_species)

    s = sub.add_parser("hatch", help="hatch a starter (no arguments: guided)")
    s.add_argument("species", nargs="?", choices=sorted(content.SPECIES), type=str.lower)
    s.add_argument("--name")
    s.set_defaults(func=cmd_hatch)

    sub.add_parser("link", help="make `promptlings` available in every shell (~/.local/bin)").set_defaults(
        func=cmd_link, skip_scan=True)

    sub.add_parser("seal", help="finish onboarding: make the look final").set_defaults(func=cmd_seal)

    s = sub.add_parser("reset", help="release your Promptling and start onboarding again")
    s.add_argument("--yes", action="store_true", help="skip the confirmation question")
    s.set_defaults(func=cmd_reset)

    s = sub.add_parser("onboarding", help="onboarding status")
    s.add_argument("--never", action="store_true", help="stop offering onboarding")
    s.set_defaults(func=cmd_onboarding, skip_scan=True)

    s = sub.add_parser("customize", help="(onboarding) describe the look in free text, or set colors, eyes, accessories, name, paint",
                       description="Describe the look in your own words, use explicit flags, or both (flags win).")
    s.add_argument("description", nargs="?", help='free text, e.g. "purple with a top hat and sleepy eyes"')
    for flag in ("--name", "--primary", "--secondary", "--accent", "--eyes-color"):
        s.add_argument(flag)
    s.add_argument("--eyes", choices=content.EYE_STYLES)
    s.add_argument("--add", action="append", metavar="ACCESSORY")
    s.add_argument("--remove", action="append", metavar="ACCESSORY")
    s.add_argument("--paint", action="append", metavar="SPEC",
                   help='custom pixels on the 32x32 sprite: "x,y=#rrggbb x1-x2,y1-y2=#rrggbb x,y=none"')
    s.add_argument("--clear-paint", action="store_true", help="remove all custom pixels")
    s.add_argument("--reset", action="store_true", help="back to the species defaults (clears paint and description)")
    s.set_defaults(func=cmd_customize)

    s = sub.add_parser("show", help="draw your creature")
    s.add_argument("--species", help="preview a starter's default look instead")
    s.add_argument("--format", choices=("auto", "blocks", "ansi", "emoji", "grid", "svg", "html"), default="auto")
    s.add_argument("--out", help="write to this file")
    s.set_defaults(func=cmd_show)

    s = sub.add_parser("doctor", help="what Promptlings detects here (troubleshooting)")
    s.add_argument("--paint", action="store_true", help="also try painting with the found Claude Code / Codex CLI")
    s.set_defaults(func=cmd_doctor, skip_scan=True)

    s = sub.add_parser("learn", help="pick an earned upgrade to learn (no argument: list them)")
    s.add_argument("skill", nargs="*", help="skill name or id")
    s.set_defaults(func=cmd_learn)

    s = sub.add_parser("tree", help="skill tree and unlock progress")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_tree)

    s = sub.add_parser("usage", help="token usage per model")
    s.add_argument("--days", type=int)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_usage)

    sub.add_parser("scan", help="rescan Claude Code / Codex logs").set_defaults(func=cmd_scan)

    s = sub.add_parser("loadout", help="show or set the battle loadout")
    s.add_argument("ids", nargs="*")
    s.add_argument("--default", action="store_true", help="use the automatic loadout")
    s.set_defaults(func=cmd_loadout)

    sub.add_parser("statusline", help="one-line status for a statusLine").set_defaults(func=cmd_statusline)

    s = sub.add_parser("gui", help="open the Promptlings app in your browser (or on your phone)")
    s.add_argument("--share", choices=remote_modes(), default="auto",
                   help="override how it is reached: local, lan (same Wi-Fi), tailscale, "
                        "tunnel (temporary PUBLIC https link); default auto picks for you")
    s.add_argument("--lan", dest="share", action="store_const", const="lan", help="same as --share lan")
    s.add_argument("--port", type=int, default=0, help="port to listen on (default: a free one)")
    s.add_argument("--no-open", action="store_true", help="don't open a browser")
    s.add_argument("--json", action="store_true", help="print the server info as JSON")
    s.add_argument("--foreground", action="store_true", help="run in this terminal (Ctrl-C stops)")
    s.add_argument("--stop", action="store_true", help="stop the background server")
    s.add_argument("--quiet", action="store_true", help=argparse.SUPPRESS)
    s.set_defaults(func=cmd_gui, skip_scan=True)

    s = sub.add_parser("hook", help="integration hooks")
    s.add_argument("event", choices=("session-start", "prompt-submit", "post-tool"))
    s.add_argument("--format", choices=("json", "codex", "text"), default="json",
                   help="json: Claude Code hook JSON; codex: hook JSON, Codex wording; text: plain stdout")
    s.set_defaults(func=cmd_hook, skip_scan=True)

    try:
        from promptlings import cli_arena
    except ImportError:
        cli_arena = None
    if cli_arena is not None:
        cli_arena.register(sub)
    return p


def _scan_and_unlock() -> dict:
    """Fold in new usage and announce fresh unlocks on stderr (keeps --json clean)."""
    ledger = usage.scan()
    st = state.load()
    if st is not None and state.is_sealed(st):
        for line in hooks.unlock_news(st, state.refresh_unlocks(st, ledger, "cli")):
            print(line, file=sys.stderr)
    return ledger


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        return interactive.home_screen(_scan_and_unlock())
    if getattr(args, "skip_scan", False):
        return args.func(args)
    args.ledger = _scan_and_unlock()
    return int(args.func(args) or 0)

