"""SessionStart hook for Claude Code (JSON) and Codex (plain text), plus the status line.

The hook must never break a session: every error is swallowed and it exits 0.
"""

from __future__ import annotations

import json
from typing import Optional

from promptlings import elements, state, usage
from promptlings.paths import home

MAX_OUTPUT = 1500
_HINT_MARKER = ".hatch_hint_shown"


def status_line(st: Optional[dict], ledger: dict) -> str:
    """One short line: ``🔥 Blaze Lv12 · Flame Mane 41%``."""
    if st is None:
        return "🥚 Promptlings: run `promptlings species` to pick a companion"
    sp = state.species_of(st)
    line = f"{elements.ELEMENT_EMOJI.get(sp.element, '')} {st['name']} Lv{state.level(st, ledger)}"
    nxt = state.next_unlock(st, ledger)
    return f"{line} · {nxt['name']} {nxt['pct']}%" if nxt else line


def unlock_news(st: dict, new_ids: list[str]) -> list[str]:
    """User-facing lines like ``🔥 Blaze learned Fire Breath! (+ spiky tail)``."""
    sp = state.species_of(st)
    emoji = elements.ELEMENT_EMOJI.get(sp.element, "")
    lines = []
    for sid in new_ids:
        skill = sp.skill(sid)
        extra = f" (+ {skill.mutation.replace('_', ' ')})" if skill.mutation else ""
        lines.append(f"{emoji} {st['name']} learned {skill.name}!{extra}")
    return lines


def pending_summary() -> Optional[str]:
    """Incoming arena challenges, if the arena module provides a summary."""
    for mod_name in ("promptlings.arena", "promptlings.cli_arena"):
        try:
            mod = __import__(mod_name, fromlist=["pending_summary"])
        except ImportError:
            continue
        fn = getattr(mod, "pending_summary", None)
        if callable(fn):
            return fn() or None
    return None


def _agent_context(st: dict, ledger: dict, news: list[str], pending: Optional[str]) -> str:
    sp = state.species_of(st)
    parts = [
        f"Promptlings: the user's companion creature is {st['name']} the {sp.name} "
        f"({sp.element}, Lv{state.level(st, ledger)}). It grows with token usage. "
        "The `promptlings` CLI has status, show, tree, customize, loadout and arena commands; "
        "the Promptlings skills (buddy, hatch, customize, skill-tree, arena) cover the details."
    ]
    if news:
        parts.append("New this session: " + "; ".join(news) + ".")
    if pending:
        parts.append(f"Arena: {pending}")
    return " ".join(parts)


def _hatch_hint() -> Optional[tuple[str, str]]:
    """One-time nudge for users who installed the plugin but never hatched."""
    marker = home() / _HINT_MARKER
    if marker.exists():
        return None
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.touch()
    return ("🥚 A Promptlings egg is waiting: run `promptlings species` to choose a companion.",
            "Promptlings is installed but no creature has hatched yet. If the user is interested, "
            "suggest `promptlings species` and `promptlings hatch <species> --name <name>`.")


def _messages() -> Optional[tuple[str, str]]:
    """(user message, agent context) or None if there is nothing to say."""
    ledger = usage.scan()
    st = state.load()
    if st is None:
        return _hatch_hint()
    news = unlock_news(st, state.refresh_unlocks(st, ledger))
    pending = pending_summary()
    user_bits = news + ([f"⚔️ {pending}"] if pending else [])
    return " · ".join(user_bits), _agent_context(st, ledger, news, pending)


def render(user_msg: str, context: str, fmt: str) -> str:
    if fmt == "text":
        return "\n".join(x for x in (user_msg, context) if x)[:MAX_OUTPUT]
    out: dict = {"hookSpecificOutput": {"hookEventName": "SessionStart",
                                        "additionalContext": context[:MAX_OUTPUT - 300]}}
    if user_msg:
        out["systemMessage"] = user_msg[:280]
    return json.dumps(out, ensure_ascii=False)


def session_start(fmt: str = "json") -> int:
    """Scan, unlock, and print the hook payload. Always returns 0."""
    try:
        msgs = _messages()
        if msgs:
            print(render(*msgs, fmt=fmt))
    except Exception:  # a hook must never break the session
        pass
    return 0

