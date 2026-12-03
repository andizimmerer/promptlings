"""Arena and practice-battle subcommands, registered into the main CLI parser."""

from __future__ import annotations

import argparse
import json
import re
import secrets
import webbrowser
from pathlib import Path
from typing import Optional

from promptlings import arena, autosync, battle, content, elements, interactive, paths, state, usage
from promptlings.arena import Arena, ArenaError, Config, clean_text

WILD_ID_RE = re.compile(r"^wild-[0-9a-f]{8}$")
STATUS_LABEL = {
    "pending": "waiting for answer", "expired": "expired", "declined": "declined",
    "awaiting_reveal": "accepted, waiting for reveal", "ready": "ready to fight",
    "fought": "fought", "void": "VOID", "forfeit": "forfeit",
}


# ---- glue ----------------------------------------------------------------


def _ledger(args: argparse.Namespace) -> dict:
    ledger = getattr(args, "ledger", None)
    return ledger if ledger is not None else usage.scan()


def _me(args: argparse.Namespace, handle: str) -> tuple[dict, dict, dict]:
    return me(_ledger(args), handle)


def me(ledger: dict, handle: str) -> tuple[dict, dict, dict]:
    """(state, snapshot, card) stamped with the arena handle."""
    st = state.load()
    if st is None:
        raise ArenaError("no Promptling hatched yet; run `promptlings hatch` first")
    snap = dict(state.snapshot(st, ledger), trainer=handle)
    card = dict(state.public_card(st, ledger), trainer=handle)
    return st, snap, card


def open_arena() -> tuple[Config, Arena]:
    cfg = Config.load()
    if cfg is None:
        raise ArenaError("arena not set up; run `promptlings arena setup --git URL` or `--dir PATH`")
    return cfg, Arena(arena.open_transport(cfg), cfg.handle)


def _replay_dir() -> Path:
    return paths.home() / "replays"


def write_replay(name: str, fight: dict) -> Optional[Path]:
    """Render a replay HTML file; None when the renderer is unavailable."""
    try:
        from promptlings.render import replay
    except ImportError:
        return None
    out = _replay_dir() / f"{name}.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(replay.html(fight), encoding="utf-8")
    return out


def _species_name(card: dict) -> str:
    sp = content.SPECIES.get(str(card.get("species")))
    return sp.name if sp else clean_text(card.get("species") or "?", 20)


def card_line(card: dict) -> dict:
    rec = card.get("record") if isinstance(card.get("record"), dict) else {}
    el = str(card.get("element", ""))
    app = card.get("appearance") if isinstance(card.get("appearance"), dict) else {}
    return {
        "creature": clean_text(card.get("name") or "?", 24),
        "species": f"{elements.ELEMENT_EMOJI.get(el, '')} {_species_name(card)}/{clean_text(el, 10)}",
        "level": clean_text(card.get("level_band", "?"), 10),
        "record": f"{rec.get('wins', 0)}-{rec.get('losses', 0)}" + (
            f" (streak {rec['streak']})" if isinstance(rec.get("streak"), int) and rec["streak"] > 1 else ""),
        "power": f"~{card.get('power_rumor', '?')}",
        "mutations": ", ".join(clean_text(m, 20).replace("_", " ")
                               for m in app.get("mutations", []) if isinstance(m, str)) or "-",
    }


def _table(rows: list[list[str]]) -> str:
    widths = [max(len(r[i]) for r in rows) for i in range(len(rows[0]))]
    return "\n".join("  ".join(c.ljust(w) for c, w in zip(r, widths)).rstrip() for r in rows)


def _play_by_play(fight: dict) -> str:
    lines = []
    for ev in fight["events"]:
        prefix = "" if ev["type"] in ("intro", "end") else f"R{ev['round']:>2} "
        lines.append(prefix + ev["text"])
    return "\n".join(lines)


def _report(st: dict, ch: arena.Challenge, handle: str) -> str:
    """Credit a newly finished challenge to my creature (once) and describe it."""
    rec = ch.record or {}
    note = clean_text(rec.get("note"), 200)
    if rec.get("result") not in ("fought", "forfeit"):
        return f"{ch.id} vs {ch.opponent(handle)}: {note}"
    won = rec.get("winner") == handle
    state.apply_battle_result(st, ch.id, won)
    line = f"{ch.id}: you {'WON' if won else 'lost'} against {ch.opponent(handle)}. {note}"
    if rec.get("battle"):
        path = write_replay(ch.id, rec["battle"])
        if path:
            line += f"\n    replay: {path}"
    return line


# ---- handlers ------------------------------------------------------------


def setup(git: Optional[str] = None, folder: Optional[str] = None, handle: Optional[str] = None,
          every: int = autosync.DEFAULT_INTERVAL) -> Config:
    """Connect to a team git repo or shared folder and save the arena config."""
    handle = arena.validate_handle(handle or default_handle())
    every = max(30, every)
    if git:
        cfg = Config("git", git, handle, every)
    elif folder:
        path = Path(folder).expanduser().resolve()
        for d in arena.DIRS:
            (path / d).mkdir(parents=True, exist_ok=True)
        cfg = Config("dir", str(path), handle, every)
    else:
        raise ArenaError("give a git URL or a shared folder")
    arena.open_transport(cfg).pull()
    cfg.save()
    return cfg


def cmd_setup(args: argparse.Namespace) -> int:
    cfg = setup(args.git, args.dir, args.handle, args.sync_interval)
    handle, every = cfg.handle, cfg.sync_interval
    print(f"Arena ready ({cfg.transport}: {cfg.location}) as '{handle}'. It syncs automatically in "
          f"the background (every {every // 60} min while you work); `promptlings arena sync` forces one now.")
    return 0


def default_handle() -> str:
    st = state.load()
    raw = (st or {}).get("handle") or state.default_handle()
    return re.sub(r"[^a-z0-9_-]", "", raw.lower())[:32] or "trainer"


def sync(ledger: dict) -> tuple[list[str], list[arena.Challenge]]:
    """Sync now: (news about finished challenges, incoming challenges waiting for an answer).

    Raises ``autosync.Busy`` when another sync holds the lock.
    """
    cfg, ar = open_arena()
    st, _, card = me(ledger, cfg.handle)
    with autosync.lock():
        done = ar.sync(card)
    news = [_report(st, ch, cfg.handle) for ch in done]
    waiting = [c for c in ar.mine() if c.status == "pending" and c.defender == cfg.handle]
    return news, waiting


def cmd_sync(args: argparse.Namespace) -> int:
    try:
        news, waiting = sync(_ledger(args))
    except autosync.Busy:
        if not args.background:
            print("Another sync is running right now; try again in a moment.")
        return 0
    if args.background:  # announced by the next hook run instead
        autosync.push_news(news)
        return 0
    print("\n".join(news) if news else "Synced. No new results.")
    if waiting:
        print(f"{len(waiting)} challenge(s) waiting in your inbox: `promptlings arena inbox`.")
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    _, ar = open_arena()
    ar.transport.pull()
    cards = ar.trainers()
    if not cards:
        print("Nobody here yet. Run `promptlings arena sync` to publish your card.")
        return 0
    rows = [["handle", "creature", "species", "level", "W-L", "power", "mutations"]]
    for handle, card in cards.items():
        c = card_line(card)
        mark = " (you)" if handle == ar.handle else ""
        rows.append([handle + mark, c["creature"], c["species"], c["level"], c["record"], c["power"], c["mutations"]])
    print(_table(rows))
    print("\nPower is a ±20% rumor and mutations hint at unlocked skills. Challenging is a gamble!")
    return 0


def cmd_scout(args: argparse.Namespace) -> int:
    _, ar = open_arena()
    ar.transport.pull()
    card = ar.trainers().get(args.handle)
    if card is None:
        raise ArenaError(f"no trainer {args.handle!r}; see `promptlings arena list`")
    c = card_line(card)
    try:
        from promptlings.render import emoji
        if isinstance(card.get("appearance"), dict):
            print(emoji.render(card["appearance"]))
    except ImportError:
        pass
    print(f"{args.handle}'s {c['creature']} — {c['species']}, level {c['level']}")
    print(f"Record {c['record']} · rumored power {c['power']} · {card.get('skill_count', '?')} skills unlocked")
    print(f"Visible mutations: {c['mutations']}")
    return 0


def challenge(ledger: dict, target: str, message: str = "") -> arena.Challenge:
    cfg, ar = open_arena()
    _, snap, card = me(ledger, cfg.handle)
    ar.transport.pull()
    ch = ar.challenge(target, message, snap, card)
    ar.transport.push(f"promptlings: {cfg.handle} challenges {target}")
    return ch


def cmd_challenge(args: argparse.Namespace) -> int:
    ch = challenge(_ledger(args), args.handle, args.message or "")
    print(f"Challenge {ch.id} sent to {args.handle}. Your creature is sealed (commitment "
          f"{ch.data['commitment'][:12]}…). It expires in {arena.CHALLENGE_TTL.days} days.")
    return 0


def cmd_inbox(args: argparse.Namespace) -> int:
    cfg, ar = open_arena()
    ar.transport.pull()
    mine = ar.mine()
    incoming = [c for c in mine if c.defender == cfg.handle and c.status == "pending"]
    outgoing = [c for c in mine if c.challenger == cfg.handle and c.status in ("pending", "awaiting_reveal", "ready")]
    if not incoming and not outgoing:
        print("Inbox empty. Pick a fight with `promptlings challenge HANDLE`.")
        return 0
    for ch in incoming:
        card = ch.data.get("challenger_card")
        c = card_line(card if isinstance(card, dict) else {})
        msg = clean_text(ch.data.get("message"), arena.MESSAGE_MAX)
        print(f"⚔️  {ch.id} from {ch.challenger}: {c['creature']} ({c['species']}, lv {c['level']}, "
              f"{c['record']}, power {c['power']}, mutations: {c['mutations']})")
        if msg:
            print(f'    "{msg}"')
        print(f"    accept: promptlings accept {ch.id}   decline: promptlings decline {ch.id}")
    for ch in outgoing:
        print(f"→  {ch.id} to {ch.defender}: {STATUS_LABEL[ch.status]}")
    if incoming and interactive.is_interactive():
        return _answer_interactively(args, incoming)
    return 0


def _answer_interactively(args: argparse.Namespace, incoming: list) -> int:
    """In a terminal: accept / decline / skip each incoming challenge with one key."""
    for ch in incoming:
        answer = interactive.ask(f"\n{ch.challenger} wants to fight! [a]ccept, [d]ecline or [s]kip?", "s")
        if answer is None:
            return 0
        choice = answer.lower()[:1]
        if choice in ("a", "d"):
            handler = cmd_accept if choice == "a" else cmd_decline
            handler(argparse.Namespace(**{**vars(args), "id": ch.id}))
    return 0


def accept(ledger: dict, cid: str) -> arena.Challenge:
    cfg, ar = open_arena()
    _, snap, _ = me(ledger, cfg.handle)
    ar.transport.pull()
    ch = ar.accept(cid, snap)
    ar.transport.push(f"promptlings: {cfg.handle} accepts {ch.id}")
    return ch


def decline(cid: str) -> arena.Challenge:
    cfg, ar = open_arena()
    ar.transport.pull()
    ch = ar.decline(cid)
    ar.transport.push(f"promptlings: {cfg.handle} declines {ch.id}")
    return ch


def cmd_accept(args: argparse.Namespace) -> int:
    ch = accept(_ledger(args), args.id)
    print(f"Accepted! The battle resolves automatically once {ch.challenger}'s Promptling syncs and "
          f"reveals itself (they forfeit after {arena.REVEAL_TTL.days} days). You'll be told the result.")
    return 0


def cmd_decline(args: argparse.Namespace) -> int:
    ch = decline(args.id)
    print(f"Declined challenge {ch.id} from {ch.challenger}.")
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    cfg, ar = open_arena()
    ar.transport.pull()
    mine = sorted(ar.mine(), key=lambda c: c.created, reverse=True)
    if not mine:
        print("No challenges yet.")
        return 0
    rows = [["id", "role", "opponent", "status", "result"]]
    for ch in mine:
        rec = ch.record or {}
        if rec.get("result") in ("fought", "forfeit"):
            result = "won" if rec.get("winner") == cfg.handle else "lost"
        else:
            result = "-"
        role = "challenger" if ch.challenger == cfg.handle else "defender"
        rows.append([ch.id, role, ch.opponent(cfg.handle), STATUS_LABEL.get(ch.status, ch.status), result])
    print(_table(rows))
    return 0


def load_fight(fid: str) -> dict:
    if WILD_ID_RE.match(fid):
        data = arena.read_json(wild_dir() / f"{fid}.json")
        if data is None:
            raise ArenaError(f"no practice battle {fid!r}")
        return data
    _, ar = open_arena()
    rec = ar.battle_record(fid)
    if rec is None:
        raise ArenaError(f"no battle record for {fid!r} (try `promptlings arena sync`)")
    if not isinstance(rec.get("battle"), dict):
        raise ArenaError(f"{fid} has no fight to replay: {clean_text(rec.get('note'), 200)}")
    return rec["battle"]


def cmd_replay(args: argparse.Namespace) -> int:
    fight = load_fight(args.id)
    path = write_replay(args.id, fight)
    if path is None:
        print("Replay renderer unavailable; here is the play-by-play:\n" + _play_by_play(fight))
    else:
        print(f"Replay: {path}")
        if args.open:
            webbrowser.open(path.resolve().as_uri())
    if args.gif:
        try:
            from promptlings.render import gif
            gif.write(fight, args.gif)
            print(f"GIF: {args.gif}")
        except (ImportError, RuntimeError) as exc:
            print(f"GIF export unavailable ({exc}); `pip install Pillow` enables it.")
    return 0


def wild_dir() -> Path:
    return paths.home() / "battles"


def wild(ledger: dict, level: Optional[int] = None) -> tuple[str, dict]:
    """Fight (and save) a practice battle; returns (battle id, battle)."""
    st = state.load()
    if st is None:
        raise ArenaError("no Promptling hatched yet; run `promptlings hatch` first")
    mine = state.snapshot(st, ledger)
    seed = secrets.token_hex(4)
    foe = battle.wild_opponent(level or mine["level"], seed)
    fight = battle.simulate(mine, foe, seed)
    fid = f"wild-{seed}"
    record = wild_dir() / f"{fid}.json"
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text(json.dumps(fight, indent=1, ensure_ascii=False), encoding="utf-8")
    return fid, fight


def cmd_wild(args: argparse.Namespace) -> int:
    fid, fight = wild(_ledger(args), args.level)
    print(_play_by_play(fight))
    path = write_replay(fid, fight)
    print(f"\nPractice only — form unchanged. Replay: {path or f'promptlings replay {fid}'}")
    return 0


# ---- registration --------------------------------------------------------


def _guard(func):
    def run(args: argparse.Namespace) -> int:
        try:
            return func(args)
        except ArenaError as exc:
            print(f"arena: {exc}")
            return 1
    return run


def register(subparsers: argparse._SubParsersAction) -> None:
    ar = subparsers.add_parser("arena", help="battle coworkers' creatures")
    asub = ar.add_subparsers(dest="arena_cmd", metavar="{setup,sync,list,scout,inbox,history}")
    s = asub.add_parser("setup", help="connect to a team git repo or shared folder")
    where = s.add_mutually_exclusive_group(required=True)
    where.add_argument("--git", metavar="URL", help="private team git repo")
    where.add_argument("--dir", metavar="PATH", help="shared folder")
    s.add_argument("--handle", help="your arena handle (a-z, 0-9, _ or -)")
    s.add_argument("--sync-interval", type=int, default=300, metavar="SECONDS",
                   help="how often to sync automatically in the background (default 300, min 30)")
    s.set_defaults(func=_guard(cmd_setup), skip_scan=True)
    s = asub.add_parser("sync", help="sync now (also runs automatically in the background)")
    s.add_argument("--background", action="store_true", help=argparse.SUPPRESS)
    s.set_defaults(func=_guard(cmd_sync))
    asub.add_parser("list", help="coworkers' fuzzy cards").set_defaults(func=_guard(cmd_list), skip_scan=True)
    s = asub.add_parser("scout", help="look closer at one trainer")
    s.add_argument("handle")
    s.set_defaults(func=_guard(cmd_scout), skip_scan=True)
    asub.add_parser("inbox", help="incoming and outgoing challenges").set_defaults(func=_guard(cmd_inbox), skip_scan=True)
    asub.add_parser("history", help="all your challenges and results").set_defaults(func=_guard(cmd_history), skip_scan=True)

    for name, text in (("challenge", "challenge a coworker"), ("fight", "same as challenge")):
        s = subparsers.add_parser(name, help=text)
        s.add_argument("handle")
        s.add_argument("--message", "-m", help="trash talk (≤200 chars)")
        s.set_defaults(func=_guard(cmd_challenge))
    subparsers.add_parser("inbox", help="answer challenges (same as arena inbox)").set_defaults(
        func=_guard(cmd_inbox), skip_scan=True)
    subparsers.add_parser("sync", help="sync the arena now (same as arena sync)").set_defaults(
        func=_guard(cmd_sync), background=False)
    s = subparsers.add_parser("accept", help="accept a challenge")
    s.add_argument("id")
    s.set_defaults(func=_guard(cmd_accept))
    s = subparsers.add_parser("decline", help="decline a challenge")
    s.add_argument("id")
    s.set_defaults(func=_guard(cmd_decline), skip_scan=True)
    s = subparsers.add_parser("replay", help="render a battle replay")
    s.add_argument("id")
    s.add_argument("--gif", metavar="PATH", help="also export a GIF (needs Pillow)")
    s.add_argument("--open", action="store_true", help="open the replay in a browser")
    s.set_defaults(func=_guard(cmd_replay), skip_scan=True)
    s = subparsers.add_parser("wild", help="practice battle against a wild creature")
    s.add_argument("--level", type=int, help="opponent level (default: yours)")
    s.set_defaults(func=_guard(cmd_wild))
