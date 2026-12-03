"""Interactive terminal flows: the home screen and the hatching wizard.

Running ``promptlings`` with no arguments lands here. In a real terminal it
walks the user through hatching (pick, name, describe, lock in) or shows the
creature with its status and what to try next. Without a terminal (agents,
pipes) it prints plain hints instead and never waits for input.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Optional, Sequence

from promptlings import content, describe, elements, state

NAME_IDEAS = {
    "emberkit": ("Blaze", "Cinder", "Sparky"), "pebblop": ("Pebbles", "Boulder", "Rocky"),
    "drizzlet": ("Bubbles", "Splash", "Misty"), "mossnap": ("Sprout", "Clover", "Mossy"),
    "sparkowl": ("Volta", "Zappy", "Hoot"), "gustail": ("Zephyr", "Breeze", "Gusto"),
}
GOLD, DIM, RESET = "\x1b[1;38;2;245;197;24m", "\x1b[2m", "\x1b[0m"


def is_interactive() -> bool:
    return sys.stdin.isatty() and sys.stdout.isatty()


def _color() -> bool:
    return sys.stdout.isatty() and "NO_COLOR" not in os.environ


def gold(text: str) -> str:
    return f"{GOLD}{text}{RESET}" if _color() else text


def dim(text: str) -> str:
    return f"{DIM}{text}{RESET}" if _color() else text


def ask(prompt: str, default: str = "") -> Optional[str]:
    """One line of input; None when the user bails out (Ctrl-C / Ctrl-D)."""
    hint = f" [{default}]" if default else ""
    try:
        answer = input(f"{prompt}{hint} ").strip()
    except (EOFError, KeyboardInterrupt):
        print()
        return None
    return answer or default


def confirm(prompt: str, default: bool = False) -> bool:
    answer = ask(f"{prompt} ({'Y/n' if default else 'y/N'})")
    if not answer:
        return default
    return answer.lower().startswith("y")


# ---- art ---------------------------------------------------------------------


def _look(sp: content.Species) -> dict:
    return {"species": sp.id, "palette": dict(sp.palette), "eyes": state.DEFAULT_EYES,
            "accessories": [], "mutations": [], "badges": []}


def card(look: dict, text: Sequence[str]) -> str:
    """The creature in colored blocks with lines of text beside it."""
    from promptlings.render import blocks

    art = blocks.lines(look, color=_color())
    width = blocks.width(look)
    top = max(0, (len(art) - len(text)) // 2)
    rows = [""] * top + list(text)
    rows += [""] * (len(art) - len(rows))
    art += [" " * width] * (len(rows) - len(art))
    return "\n".join(f"{a}{' ' * (width - blocks.visible_len(a))}   {t}".rstrip() for a, t in zip(art, rows))


def creature_card(st: dict, ledger: dict, headline: str = "") -> str:
    sp = state.species_of(st)
    rec = st.get("record", {})
    nxt = state.next_unlock(st, ledger)
    text = [gold(headline)] if headline else []
    text += [gold(f"{st['name']} the {sp.name}") if not headline else f"{st['name']} the {sp.name}",
             f"{elements.ELEMENT_EMOJI.get(sp.element, '')} {sp.element} · Lv {state.level(st, ledger)}"
             f" · {rec.get('wins', 0)}W-{rec.get('losses', 0)}L"]
    ready = state.ready_skills(st, ledger) if state.is_sealed(st) else []
    if ready:
        text.append(gold(f"✨ {len(ready)} upgrade{'s' if len(ready) > 1 else ''} ready to learn!"))
    elif nxt:
        text.append(f"next: {nxt['name']} {nxt['pct']}%")
    return card(state.appearance(st), text)


def gallery() -> str:
    from promptlings.render import blocks

    items = [(f"{i} {sp.name}", _look(sp)) for i, sp in enumerate(content.SPECIES.values(), 1)]
    return blocks.gallery(items, color=_color())


# ---- the wizard --------------------------------------------------------------


def _pick_species() -> Optional[content.Species]:
    starters = list(content.SPECIES.values())
    print(gold("CHOOSE YOUR PROMPTLING!") + "\n")
    print(gallery() + "\n")
    for i, sp in enumerate(starters, 1):
        print(f"  {i}  {elements.ELEMENT_EMOJI.get(sp.element, '')} {sp.name:<9} {dim(sp.blurb)}")
    print()
    while True:
        answer = ask("Pick 1-6 (or type a name):")
        if answer is None:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(starters):
            return starters[int(answer) - 1]
        match = [sp for sp in starters if sp.name.lower().startswith(answer.lower()) or sp.id == answer.lower()]
        if len(match) == 1:
            return match[0]
        print("Hmm, that's not one of the six. Try a number from 1 to 6.")


def _describe(st: dict, ledger: dict) -> bool:
    """Ask for a look until the user locks it in. False if they bail out."""
    while True:
        print()
        words = ask("Describe its look in your own words (Enter keeps the default):")
        if words is None:
            return False
        if words:
            meant = describe.interpret(words)
            try:
                state.customize(st, primary=meant.colors.get("primary"), secondary=meant.colors.get("secondary"),
                                accent=meant.colors.get("accent"), eyes_color=meant.colors.get("eyes"),
                                eyes=meant.eyes, add=meant.accessories, name=meant.name, description=words,
                                clear_paint=True)
            except ValueError as e:
                print(f"Couldn't apply that: {e}")
                continue
            note = _auto_paint(st, meant.leftover) if meant.leftover else ""
            print(f"\n{creature_card(st, ledger, 'NEW LOOK!')}\n")  # once, with the painted details
            if meant.applied():
                print(dim(f"Applied: {', '.join(meant.applied())}"))
            if note:
                print(dim(note))
        answer = ask("Lock it in? Its look is final afterwards. (Y = lock in, c = change)", "Y")
        if answer is None:
            return False
        if not answer.lower().startswith("c"):
            state.seal(st)
            return True


def _auto_paint(st: dict, details: str) -> str:
    """Paint what presets can't express with the local Claude Code / Codex CLI; a note for the user."""
    from promptlings import painter

    tool = painter.backend()
    if tool is None:
        return (f"Details like \"{details}\" need hand-painting: ask your agent "
                "(it can paint pixels) or use `promptlings customize --paint`.")
    print(dim(f"{tool.capitalize()} is painting \"{details}\"... (a few seconds)"), flush=True)
    try:
        state.customize(st, paint=painter.paint(state.appearance(st), details, tool))
    except (painter.PaintError, ValueError) as e:
        return f"Couldn't paint \"{details}\" automatically ({e}). Try `promptlings customize --paint`."
    return f"Painted: {details}"


def wizard(ledger: dict, st: Optional[dict] = None) -> int:
    """Hatch (or finish hatching) a Promptling interactively."""
    if st is None:
        print(dim("(Ctrl-C to stop at any time)\n"))
        sp = _pick_species()
        if sp is None:
            return 1
        ideas = NAME_IDEAS.get(sp.id, ("Buddy",))
        name = ask(f"\nName your {sp.name} (ideas: {', '.join(ideas)}):", ideas[0])
        if name is None:
            return 1
        st = state.hatch(sp.id, name)
        print(f"\n{creature_card(st, ledger, 'IT HATCHED!')}")
    else:
        print(f"{creature_card(st, ledger, 'ALMOST THERE!')}\n")
        print(f"{st['name']} hatched, but its look isn't final yet.")
    if not _describe(st, ledger):
        print("No problem. Run `promptlings` again to finish later.")
        return 1
    print(f"\n{creature_card(st, ledger, 'LOCKED IN!')}\n")
    ready = state.ready_skills(st, ledger)
    if ready:
        print(gold(f"Your last {state.NEST_EGG_DAYS} days of prompting already earned "
                   f"{len(ready)} upgrade{'s' if len(ready) > 1 else ''}!"))
        learn_menu(st, ledger)
        print()
    print("It grows with your Claude / Codex token usage. Try:")
    print(TIPS)
    return 0


def learn_menu(st: dict, ledger: dict) -> int:
    """Let the user pick earned upgrades one at a time."""
    from promptlings.cli import skill_line

    while True:
        ready = state.ready_skills(st, ledger)
        if not ready:
            nxt = state.next_unlock(st, ledger)
            print("No upgrades waiting right now." + (f" Next up: {nxt['name']} ({nxt['pct']}%)." if nxt else ""))
            return 0
        print(f"\n{gold('CHOOSE AN UPGRADE')}  {dim('(you can learn the rest later)')}")
        for i, skill in enumerate(ready, 1):
            print(f"  {i}  {skill_line(skill)}")
        choices = "1" if len(ready) == 1 else f"1-{len(ready)}"
        answer = ask(f"Learn which? {choices} (Enter = later):")
        if not answer:
            print(dim("Saved for later: `promptlings learn` picks up here."))
            return 0
        pick = ready[int(answer) - 1] if answer.isdigit() and 1 <= int(answer) <= len(ready) else \
            state.find_skill(st, answer)
        if pick is None or pick not in ready:
            print("That's not one of the ready upgrades.")
            continue
        state.learn(st, ledger, pick.id)
        headline = f"LEARNED {pick.name.upper()}!"
        print(f"\n{creature_card(st, ledger, headline)}")


TIPS = "\n".join(f"  {cmd:<28} {dim(what)}" for cmd, what in (
    ("promptlings learn", "pick upgrades your tokens earned"),
    ("promptlings tree", "skill tree and next unlocks"),
    ("promptlings wild", "practice battle (no stakes)"),
    ("promptlings fight <coworker>", "challenge someone in the arena"),
    ("promptlings inbox", "answer challenges"),
    ("promptlings usage", "token usage per model"),
    ("promptlings gui", "the full app in your browser"),
    ("promptlings --help", "everything else"),
))


def home_screen(ledger: dict) -> int:
    """What bare ``promptlings`` shows."""
    st = state.load()
    if st is None:
        if is_interactive():
            return wizard(ledger)
        print("No Promptling yet! Run `promptlings` in a terminal to hatch one, "
              "or ask your agent to \"hatch my promptling\".")
        return 0
    if not state.is_sealed(st) and is_interactive():
        return wizard(ledger, st)
    print(f"\n{creature_card(st, ledger)}\n")
    if state.ready_skills(st, ledger) and is_interactive():
        if confirm("Pick your upgrades now?", default=True):
            learn_menu(st, ledger)
            print()
    print(TIPS)
    return 0


# ---- putting the command on PATH ---------------------------------------------


_FINDER = """#!/bin/sh
# Written by `promptlings link`: runs the newest Promptlings plugin install.
for p in $(ls -td "$HOME"/.claude/plugins/cache/*/promptlings/*/bin/promptlings 2>/dev/null) "{fallback}"; do
  [ -x "$p" ] && exec "$p" "$@"
done
echo "promptlings: no install found (reinstall the plugin)" >&2
exit 1
"""


def link_cli(bin_dir: Optional[Path] = None) -> int:
    """Put `promptlings` on the shell PATH (~/.local/bin).

    Checkouts get a symlink. Plugin installs live in a versioned cache folder
    that changes on every update, so they get a tiny launcher that always runs
    the newest cached copy instead.
    """
    launcher = Path(__file__).resolve().parents[2] / "bin" / "promptlings"
    if not launcher.exists():
        print("This install has no bin/promptlings launcher (pip install? then it's already on PATH).")
        return 1
    bin_dir = bin_dir or Path.home() / ".local" / "bin"
    target = bin_dir / "promptlings"
    bin_dir.mkdir(parents=True, exist_ok=True)
    if target.exists() or target.is_symlink():
        ours = target.is_symlink() or "promptlings link" in target.read_text(errors="ignore")
        if not ours:
            print(f"{target} exists and isn't ours; leaving it alone.")
            return 1
        target.unlink()
    if "/plugins/cache/" in launcher.as_posix():
        target.write_text(_FINDER.format(fallback=launcher))
        target.chmod(0o755)
        print(f"Installed {target} (follows plugin updates)")
    else:
        target.symlink_to(launcher)
        print(f"Linked {target} -> {launcher}")
    if str(bin_dir) not in os.environ.get("PATH", "").split(os.pathsep):
        print(f'{bin_dir} is not on your PATH yet. Add this to your shell profile:\n  export PATH="{bin_dir}:$PATH"')
    print("Now just type: promptlings")
    return 0
