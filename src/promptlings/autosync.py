"""Automatic arena syncing in the background, and the queues hooks report from.

Hooks call :func:`spawn` on session start and on every prompt. It starts a
detached ``promptlings arena sync --background`` at most once per sync interval,
so hooks never wait on the network. The background sync records what happened
(battle results) in a news queue, which the next hook run announces. New
incoming challenges are announced once each so the agent can ask the user.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Optional

from promptlings import paths
from promptlings.arena import Arena, Challenge, Config, open_transport, read_json, _write_json

DEFAULT_INTERVAL = 300  # seconds between background syncs
LOCK_STALE = 600  # a lock older than this belongs to a crashed sync
LOG_MAX = 256 * 1024


class Busy(Exception):
    """Another sync is already running."""


def _file(name: str) -> Path:
    return paths.home() / name


def interval(cfg: Config) -> int:
    env = os.environ.get("PROMPTLINGS_SYNC_INTERVAL")
    if env and env.isdigit():
        return int(env)
    return cfg.sync_interval


def due(cfg: Config, now: Optional[float] = None) -> bool:
    stamp = read_json(_file("arena-sync.json")) or {}
    last = stamp.get("started", 0)
    now = time.time() if now is None else now
    return not isinstance(last, (int, float)) or now - last >= interval(cfg)


def spawn() -> bool:
    """Start a background sync if the arena is set up and one is due. Never blocks."""
    cfg = Config.load()
    if cfg is None or not due(cfg):
        return False
    _write_json(_file("arena-sync.json"), {"started": time.time()})
    log = _file("logs") / "arena-sync.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.exists() and log.stat().st_size > LOG_MAX:
        log.unlink()
    src = str(Path(__file__).resolve().parent.parent)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [src, os.environ.get("PYTHONPATH")])))
    with open(log, "a", encoding="utf-8") as out:
        subprocess.Popen(
            [sys.executable, "-m", "promptlings", "arena", "sync", "--background"],
            stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
            env=env, start_new_session=True, close_fds=True,
        )
    return True


@contextmanager
def lock() -> Iterator[None]:
    """Exclusive sync lock; raises Busy if another live sync holds it."""
    path = _file("arena-sync.lock")
    path.parent.mkdir(parents=True, exist_ok=True)
    for _ in range(2):
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            try:
                if time.time() - path.stat().st_mtime < LOCK_STALE:
                    raise Busy() from None
                path.unlink()
            except FileNotFoundError:
                pass
    else:
        raise Busy()
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


# ---- news queue (battle results found by background syncs) ---------------


def push_news(lines: list[str]) -> None:
    if not lines:
        return
    path = _file("arena-news.json")
    items = (read_json(path) or {}).get("items", [])
    _write_json(path, {"items": items + lines})


def peek_news() -> list[str]:
    """Queued news without consuming it (the next hook run still announces it)."""
    return [str(x) for x in (read_json(_file("arena-news.json")) or {}).get("items", [])]


def pop_news() -> list[str]:
    path = _file("arena-news.json")
    items = (read_json(path) or {}).get("items", [])
    if items:
        path.unlink(missing_ok=True)
    return [str(x) for x in items]


# ---- incoming challenges the user has not been asked about yet -----------


def incoming() -> list[Challenge]:
    """Pending challenges addressed to me, from local files only."""
    cfg = Config.load()
    if cfg is None:
        return []
    transport = open_transport(cfg)
    if not transport.root.is_dir():
        return []
    return [c for c in Arena(transport, cfg.handle).mine()
            if c.status == "pending" and c.defender == cfg.handle]


def take_unasked() -> list[Challenge]:
    """Incoming challenges not yet announced; marks them as announced."""
    path = _file("arena-asked.json")
    asked = set((read_json(path) or {}).get("ids", []))
    fresh = [c for c in incoming() if c.id not in asked]
    if fresh:
        _write_json(path, {"ids": sorted(asked | {c.id for c in fresh})})
    return fresh


def describe(ch: Challenge) -> dict:
    """Fuzzy, sanitized facts about a challenge for prompts and popups."""
    from promptlings.cli_arena import card_line  # local import: cli_arena imports this module

    card = ch.data.get("challenger_card")
    c = card_line(card if isinstance(card, dict) else {})
    return {"id": ch.id, "from": ch.challenger, **c,
            "message": json.dumps(ch.data.get("message") or "", ensure_ascii=False)}
