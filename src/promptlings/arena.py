"""Coworker arena: challenges over a shared folder or a private team git repo.

Layout under the arena root (every file is owned by exactly one trainer)::

    trainers/<handle>.json    public fuzzy card               (owner)
    challenges/<id>.json      commitment + challenger card    (challenger)
    responses/<id>.json       accept (+ snapshot, salt) / decline (defender)
    reveals/<id>.json         challenger snapshot + salt      (challenger)
    battles/<id>.json         deterministic outcome           (either party, write-once)

Commit-reveal: the challenge publishes only ``snapshot_digest(snapshot, salt)``.
The defender accepts with their full snapshot, then the challenger reveals; a
reveal that does not match the commitment voids the battle. The battle seed is
``sha256(id + challenger_salt + defender_salt)`` so anyone can re-verify it.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import subprocess
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Callable, Optional, Protocol

from promptlings import battle, content, paths

HANDLE_RE = re.compile(r"^[a-z0-9_-]{2,32}$")
ID_RE = re.compile(r"^\d{8}-[0-9a-f]{8}$")
CHALLENGE_TTL = timedelta(days=7)
REVEAL_TTL = timedelta(days=3)
GIT_TIMEOUT = 60
MESSAGE_MAX = 200
DIRS = ("trainers", "challenges", "responses", "reveals", "battles")


class ArenaError(Exception):
    """A user-facing arena problem (bad config, unknown challenge, git failure...)."""


# ---- small helpers -------------------------------------------------------


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_time(value: object) -> Optional[datetime]:
    try:
        return datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def clean_text(value: object, limit: int = 80) -> str:
    """Strip control characters from coworker-supplied text before printing it."""
    text = "".join(ch for ch in str(value or "") if ch.isprintable())
    return text[:limit]


def validate_handle(handle: str) -> str:
    if not HANDLE_RE.match(handle or ""):
        raise ArenaError(f"invalid handle {handle!r}: use 2-32 chars of a-z, 0-9, _ or -")
    return handle


def read_json(path: Path) -> Optional[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_json(path: Path, data: dict, private: bool = False) -> None:
    """Atomic write (dot-prefixed temp file, so readers globbing *.json never see it)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, sort_keys=True, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def new_id(now: datetime) -> str:
    return f"{now.strftime('%Y%m%d')}-{secrets.token_hex(4)}"


def battle_seed(cid: str, challenger_salt: str, defender_salt: str) -> str:
    return hashlib.sha256((cid + challenger_salt + defender_salt).encode("utf-8")).hexdigest()


# ---- config --------------------------------------------------------------


@dataclass
class Config:
    transport: str  # "git" | "dir"
    location: str  # repo URL or folder path
    handle: str
    sync_interval: int = 300  # seconds between automatic background syncs

    @staticmethod
    def path() -> Path:
        return paths.home() / "arena.json"

    @classmethod
    def load(cls) -> Optional["Config"]:
        data = read_json(cls.path())
        if not data or data.get("transport") not in ("git", "dir"):
            return None
        location = data.get("url") if data["transport"] == "git" else data.get("path")
        if not location or not HANDLE_RE.match(str(data.get("handle", ""))):
            return None
        every = data.get("sync_interval", 300)
        every = every if isinstance(every, int) and every >= 30 else 300
        return cls(data["transport"], str(location), data["handle"], every)

    def save(self) -> None:
        key = "url" if self.transport == "git" else "path"
        _write_json(self.path(), {"transport": self.transport, key: self.location,
                                  "handle": self.handle, "sync_interval": self.sync_interval})


# ---- transports ----------------------------------------------------------


class Transport(Protocol):
    root: Path

    def pull(self) -> None: ...

    def push(self, message: str) -> None: ...


class DirTransport:
    """A shared folder (network drive, synced team folder). Writes are immediately visible."""

    def __init__(self, path: Path):
        self.root = Path(path).expanduser()

    def pull(self) -> None:
        if not self.root.is_dir():
            raise ArenaError(f"arena folder {self.root} does not exist")

    def push(self, message: str) -> None:
        return None


class GitTransport:
    """A private team repo; access control is the company git host's job."""

    def __init__(self, url: str, clone_dir: Optional[Path] = None):
        self.url = url
        self.root = clone_dir or paths.home() / "arena-repo"

    def _git(self, *args: str, check: bool = True, cwd: Optional[Path] = None) -> subprocess.CompletedProcess:
        try:
            proc = subprocess.run(["git", *args], cwd=str(cwd or self.root), capture_output=True,
                                  text=True, timeout=GIT_TIMEOUT)
        except FileNotFoundError as exc:
            raise ArenaError("git is not installed") from exc
        except subprocess.TimeoutExpired as exc:
            raise ArenaError(f"git {args[0]} timed out after {GIT_TIMEOUT}s") from exc
        if check and proc.returncode != 0:
            raise ArenaError(f"git {args[0]} failed: {(proc.stderr or proc.stdout).strip()[-400:]}")
        return proc

    def _ensure_clone(self) -> None:
        if (self.root / ".git").is_dir():
            return
        self.root.parent.mkdir(parents=True, exist_ok=True)
        self._git("clone", "--quiet", self.url, str(self.root), cwd=self.root.parent)

    def _has_upstream(self) -> bool:
        if self._git("rev-parse", "--abbrev-ref", "@{u}", check=False).returncode == 0:
            return True
        # Cloned while the remote was empty: track the branch once someone has pushed it.
        self._git("fetch", "--quiet", "origin")
        branch = self._git("symbolic-ref", "--short", "HEAD").stdout.strip()
        if self._git("rev-parse", "--verify", "--quiet", f"origin/{branch}", check=False).returncode != 0:
            return False
        if self._git("rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode != 0:
            self._git("reset", "--quiet", f"origin/{branch}")  # unborn branch: adopt remote history
        self._git("branch", "--quiet", f"--set-upstream-to=origin/{branch}")
        return True

    def pull(self) -> None:
        self._ensure_clone()
        if not self._has_upstream():
            return
        # Files are per-author so conflicts are rare; the only shared files are
        # write-once battle records, where the upstream copy ("ours" during a rebase) wins.
        proc = self._git("pull", "--quiet", "--rebase", "--autostash", "-X", "ours", check=False)
        if proc.returncode != 0:
            self._git("rebase", "--abort", check=False)
            raise ArenaError(f"git pull failed: {(proc.stderr or proc.stdout).strip()[-400:]}")

    def push(self, message: str) -> None:
        self._ensure_clone()
        self._git("add", "-A", "--", *[d for d in DIRS if (self.root / d).exists()], check=False)
        if self._git("diff", "--cached", "--quiet", check=False).returncode != 0:
            self._git("commit", "--quiet", "-m", message)
        if self._git("rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode != 0:
            return  # nothing has ever been committed here
        for _ in range(3):
            if self._git("push", "--quiet", "-u", "origin", "HEAD", check=False).returncode == 0:
                return
            self.pull()
        raise ArenaError("git push kept failing after 3 attempts; run `promptlings arena sync` again")


def open_transport(cfg: Config) -> Transport:
    return GitTransport(cfg.location) if cfg.transport == "git" else DirTransport(Path(cfg.location))


# ---- arena ---------------------------------------------------------------


@dataclass
class Challenge:
    """A challenge joined with whatever response/reveal/battle files exist for it."""

    data: dict
    response: Optional[dict]
    reveal: Optional[dict]
    record: Optional[dict]
    status: str  # pending | expired | declined | awaiting_reveal | ready | fought | void | forfeit

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def challenger(self) -> str:
        return self.data["from"]

    @property
    def defender(self) -> str:
        return self.data["to"]

    @property
    def created(self) -> datetime:
        return _parse_time(self.data.get("created")) or datetime.min.replace(tzinfo=timezone.utc)

    def opponent(self, handle: str) -> str:
        return self.defender if handle == self.challenger else self.challenger


class Arena:
    def __init__(self, transport: Transport, handle: str, now: Callable[[], datetime] = utcnow):
        self.transport = transport
        self.handle = validate_handle(handle)
        self.now = now

    @property
    def root(self) -> Path:
        return self.transport.root

    def _file(self, kind: str, name: str) -> Path:
        return self.root / kind / f"{name}.json"

    @staticmethod
    def secret_path(cid: str) -> Path:
        return paths.home() / "secrets" / f"{cid}.json"

    # -- reading --

    def trainers(self) -> dict[str, dict]:
        out = {}
        for p in sorted((self.root / "trainers").glob("*.json")):
            card = read_json(p)
            if card is not None and HANDLE_RE.match(p.stem):
                out[p.stem] = card
        return out

    def challenges(self) -> list[Challenge]:
        out = []
        for p in sorted((self.root / "challenges").glob("*.json")):
            data = read_json(p)
            if (data is None or not ID_RE.match(p.stem) or data.get("id") != p.stem
                    or not HANDLE_RE.match(str(data.get("from", ""))) or not HANDLE_RE.match(str(data.get("to", "")))):
                continue
            out.append(self._join(data))
        return out

    def get(self, cid: str) -> Challenge:
        if ID_RE.match(cid or ""):
            for ch in self.challenges():
                if ch.id == cid:
                    return ch
        raise ArenaError(f"no challenge {cid!r}")

    def mine(self) -> list[Challenge]:
        return [c for c in self.challenges() if self.handle in (c.challenger, c.defender)]

    def battle_record(self, cid: str) -> Optional[dict]:
        return read_json(self._file("battles", cid)) if ID_RE.match(cid or "") else None

    def _join(self, data: dict) -> Challenge:
        cid = data["id"]
        response = read_json(self._file("responses", cid))
        if response is not None and response.get("from") != data["to"]:
            response = None  # only the defender may answer
        reveal = read_json(self._file("reveals", cid))
        if reveal is not None and reveal.get("from") != data["from"]:
            reveal = None
        record = self.battle_record(cid)
        now = self.now()
        created = _parse_time(data.get("created")) or now
        if record is not None:
            status = str(record.get("result"))
        elif response is None:
            status = "expired" if now - created > CHALLENGE_TTL else "pending"
        elif not response.get("accepted"):
            status = "declined"
        elif reveal is not None:
            status = "ready"
        else:
            answered = _parse_time(response.get("created")) or now
            status = "forfeit" if now - answered > REVEAL_TTL else "awaiting_reveal"
        return Challenge(data, response, reveal, record, status)

    # -- actions --

    def publish_card(self, card: dict) -> None:
        _write_json(self._file("trainers", self.handle), card)

    def challenge(self, target: str, message: str, snapshot: dict, card: dict) -> Challenge:
        validate_handle(target)
        if target == self.handle:
            raise ArenaError("you can't challenge yourself (yet)")
        if target not in self.trainers():
            raise ArenaError(f"no trainer {target!r} in the arena; try `promptlings arena list`")
        open_ = {"pending", "awaiting_reveal", "ready"}
        if any(c.status in open_ and {c.challenger, c.defender} == {self.handle, target} for c in self.mine()):
            raise ArenaError(f"you already have an open challenge with {target}")
        now = self.now()
        cid = new_id(now)
        salt = secrets.token_hex(32)
        _write_json(self.secret_path(cid), {"id": cid, "snapshot": snapshot, "salt": salt}, private=True)
        data = {"id": cid, "from": self.handle, "to": target, "created": _iso(now),
                "message": clean_text(message, MESSAGE_MAX),
                "commitment": battle.snapshot_digest(snapshot, salt), "challenger_card": card}
        _write_json(self._file("challenges", cid), data)
        return self._join(data)

    def _incoming(self, cid: str) -> Challenge:
        ch = self.get(cid)
        if ch.defender != self.handle:
            raise ArenaError(f"challenge {cid} is not addressed to you")
        if ch.status != "pending":
            raise ArenaError(f"challenge {cid} is {ch.status}")
        return ch

    def accept(self, cid: str, snapshot: dict) -> Challenge:
        ch = self._incoming(cid)
        _write_json(self._file("responses", cid), {
            "id": cid, "from": self.handle, "accepted": True, "created": _iso(self.now()),
            "snapshot": snapshot, "salt": secrets.token_hex(32)})
        return self._join(ch.data)

    def decline(self, cid: str) -> Challenge:
        ch = self._incoming(cid)
        _write_json(self._file("responses", cid), {
            "id": cid, "from": self.handle, "accepted": False, "created": _iso(self.now())})
        return self._join(ch.data)

    @staticmethod
    def _seen_path() -> Path:
        return paths.home() / "arena-seen.json"

    def process(self) -> list[Challenge]:
        """Auto-reveal own challenges and resolve/forfeit any of mine that are due.

        Returns my challenges whose battle record this machine has not reported before.
        """
        for ch in self.mine():
            if ch.status == "awaiting_reveal" and ch.challenger == self.handle:
                secret = read_json(self.secret_path(ch.id))
                if secret is not None:
                    _write_json(self._file("reveals", ch.id), {
                        "id": ch.id, "from": self.handle, "created": _iso(self.now()),
                        "snapshot": secret["snapshot"], "salt": secret["salt"]})
                    ch = self._join(ch.data)
            if ch.status in ("ready", "forfeit") and ch.record is None:
                path = self._file("battles", ch.id)
                if not path.exists():
                    _write_json(path, resolve(ch))
        seen = set((read_json(self._seen_path()) or {}).get("ids", []))
        fresh = [c for c in self.mine() if c.record is not None and c.id not in seen]
        if fresh:
            _write_json(self._seen_path(), {"ids": sorted(seen | {c.id for c in fresh})})
        return fresh

    def sync(self, card: dict) -> list[Challenge]:
        self.transport.pull()
        self.publish_card(card)
        done = self.process()
        self.transport.push(f"promptlings: {self.handle} sync")
        return done


def resolve(ch: Challenge) -> dict:
    """The deterministic battle record for a challenge that is ready or forfeited."""
    meta = {"id": ch.id, "challenger": ch.challenger, "defender": ch.defender,
            "date": ch.data.get("created"), "message": ch.data.get("message", "")}
    if ch.status == "forfeit":
        return {**meta, "result": "forfeit", "winner": ch.defender, "battle": None,
                "note": f"{ch.challenger} never revealed their creature. {ch.defender} wins by forfeit."}
    assert ch.response is not None and ch.reveal is not None
    snap_a, snap_b = ch.reveal.get("snapshot"), ch.response.get("snapshot")
    salt_a, salt_b = str(ch.reveal.get("salt", "")), str(ch.response.get("salt", ""))

    def void(note: str) -> dict:
        return {**meta, "result": "void", "winner": None, "battle": None, "note": note}

    if not isinstance(snap_a, dict) or battle.snapshot_digest(snap_a, salt_a) != ch.data.get("commitment"):
        return void(f"Cheater! {ch.challenger}'s revealed creature does not match their commitment. Battle void.")
    for who, snap in ((ch.challenger, snap_a), (ch.defender, snap_b)):
        problems = battle.validate_snapshot(snap)
        if not problems and snap.get("trainer") != who:
            problems = ["snapshot belongs to someone else"]
        if problems:
            return void(f"{who}'s creature failed inspection ({'; '.join(problems[:3])}). Battle void.")
    result = battle.simulate(snap_a, snap_b, battle_seed(ch.id, salt_a, salt_b))
    winner = ch.challenger if result["winner"] == "a" else ch.defender
    return {**meta, "result": "fought", "winner": winner, "battle": result,
            "note": result["events"][-1]["text"]}


# ---- session-start summary -----------------------------------------------


def _creature_label(card: object) -> str:
    card = card if isinstance(card, dict) else {}
    sp = content.SPECIES.get(str(card.get("species")))
    species = sp.name if sp else clean_text(card.get("species") or "?", 20)
    name = clean_text(card.get("name"), 24)
    return f"{species} '{name}'" if name else species


def pending_summary() -> Optional[str]:
    """One line about arena items needing attention; local files only, never the network."""
    cfg = Config.load()
    if cfg is None:
        return None
    transport = open_transport(cfg)
    if not transport.root.is_dir():
        return None
    arena = Arena(transport, cfg.handle)
    mine = arena.mine()
    incoming = [c for c in mine if c.status == "pending" and c.defender == cfg.handle]
    unrevealed = [c for c in mine if c.status == "awaiting_reveal" and c.challenger == cfg.handle]
    parts = []
    if incoming:
        who = ", ".join(f"{c.challenger} ({_creature_label(c.data.get('challenger_card'))})" for c in incoming[:3])
        more = f" and {len(incoming) - 3} more" if len(incoming) > 3 else ""
        parts.append(f"{len(incoming)} new challenge{'s' if len(incoming) > 1 else ''} from {who}{more}")
    if unrevealed:
        names = ", ".join(c.defender for c in unrevealed[:3])
        parts.append(f"{names} accepted your challenge — sync to fight")
    if not parts:
        return None
    return "⚔️ " + "; ".join(parts) + ". Check it with `promptlings arena inbox`"
