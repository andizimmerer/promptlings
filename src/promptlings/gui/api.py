"""JSON views and actions behind the GUI's ``/api`` endpoints.

Everything here wraps existing modules (``state``, ``usage``, ``cli``,
``cli_arena``, ``arena``, ``autosync``, ``sprites``); the HTTP layer lives in
``server.py``. Functions take a parsed JSON body (or query values) and return
JSON-able dicts. They raise ``ApiError`` (or ``ValueError`` / ``ArenaError``,
which the server maps to 400) for bad requests.
"""

from __future__ import annotations

import copy
import re
import threading
import time
from collections import deque
from datetime import date, timedelta
from typing import Any, Optional

from promptlings import (arena, autosync, cli, cli_arena, content, describe, hooks, interactive, models, painter, paths,
                         sprites, state, usage)
from promptlings.arena import Config, clean_text
from promptlings.render import ELEMENT_COLORS, element_color, rarity, replay

SCAN_EVERY = 10.0  # seconds between usage scans triggered by the GUI
NEWS_MAX = 20
BODY_PAINT_RE = re.compile(r"^(\d{1,2}),(\d{1,2})$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_PALETTE_KEYS = ("primary", "secondary", "accent", "eyes_color")
_KIND_LABEL = {"attack": "Attack", "buff": "Buff", "heal": "Heal", "passive": "Passive"}
_STAT_NAME = {"atk": "attack", "def": "defense", "spd": "speed"}


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


# ---- small helpers -------------------------------------------------------


def sprite(appearance: dict, frames: int = 4) -> dict:
    """Idle frames as palette-indexed strings (see ``render.replay.sprite_payload``)."""
    return replay.sprite_payload(appearance, n=frames)


def _str(body: dict, key: str, limit: int = 300) -> Optional[str]:
    value = body.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str) or len(value) > limit:
        raise ApiError(f"{key} must be a string of at most {limit} characters")
    return value


def _strs(body: dict, key: str) -> list[str]:
    value = body.get(key) or []
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        raise ApiError(f"{key} must be a list of strings")
    return value


def _paint(value: Any) -> dict:
    """Validate a ``{"x,y": "#rrggbb" | null}`` paint overlay from the browser."""
    if value is None:
        return {}
    if not isinstance(value, dict) or len(value) > describe.MAX_PAINT:
        raise ApiError(f"paint must map at most {describe.MAX_PAINT} \"x,y\" keys to colors")
    out: dict = {}
    for key, color in value.items():
        m = BODY_PAINT_RE.match(str(key))
        if not m or not all(0 <= int(g) < describe.CANVAS for g in m.groups()):
            raise ApiError(f"bad paint pixel {key!r}")
        if color is not None and not (isinstance(color, str) and HEX_RE.match(color)):
            raise ApiError(f"bad paint color {color!r}")
        out[f"{int(m.group(1))},{int(m.group(2))}"] = color.lower() if color else None
    return out


def _species_name(sid: object) -> str:
    sp = content.SPECIES.get(str(sid))
    return sp.name if sp else clean_text(sid or "?", 20)


def requirement_text(cond: dict) -> str:
    """``Opus output: 412k / 1.0M``"""
    label = cli.cond_label(cond["family"], cond["metric"])
    if cond["metric"] in ("messages", "active_days"):
        have, need = f"{cond['have']:,}", f"{cond['need']:,}"
    else:
        have, need = cli.fmt_tokens(cond["have"]), cli.fmt_tokens(cond["need"])
    return f"{label}: {have} / {need}"


def effect_text(effect: Optional[dict]) -> list[str]:
    """Short human-readable lines for a skill's effect dict."""
    out = []
    for name, p in (effect or {}).items():
        p = p if isinstance(p, dict) else {}
        turns = f" for {p['turns']} turns" if p.get("turns") else ""
        chance = f"{p['chance']}% chance to " if p.get("chance") else ""
        if name in ("burn", "soak", "root"):
            verb = {"burn": "burn", "soak": "soak (slow)", "root": "root"}[name]
            out.append(f"{chance}{verb} the foe{turns}")
        elif name == "stun":
            out.append(f"{chance}stun the foe")
        elif name in ("drain", "recoil"):
            pct = int(round(100 * float(p.get("ratio", 0))))
            out.append(f"heals {pct}% of damage dealt" if name == "drain" else f"takes {pct}% recoil")
        elif name == "multi":
            out.append(f"hits {p.get('min')}-{p.get('max')} times")
        elif name in ("shield", "heal", "regen", "thorns"):
            out.append({"shield": "shield of {}% max HP", "heal": "restores {}% max HP",
                        "regen": "regenerates {}% HP per turn", "thorns": "reflects {}% of damage taken"}
                       [name].format(p.get("pct")))
        elif name == "stat":
            stages = int(p.get("stages", 0))
            who = "own" if p.get("target") == "self" else "foe's"
            out.append(f"{'raises' if stages > 0 else 'lowers'} {who} {_STAT_NAME.get(p.get('stat'), p.get('stat'))}"
                       f" by {abs(stages)}{turns}")
        elif name == "dodge":
            out.append(f"50% evasion{turns}")
        elif name == "crit":
            out.append(f"+{p.get('bonus')}% crit chance")
        elif name == "resist":
            out.append(f"resists {p.get('element')} attacks")
        elif name == "sturdy":
            out.append("survives one knockout blow")
        elif name == "first_strike":
            out.append("always moves first")
        else:
            out.append(name.replace("_", " "))
    return out


# ---- the app -------------------------------------------------------------


class App:
    """Shared state of one GUI server: a cached ledger, a news feed and one lock."""

    def __init__(self, autosync_enabled: bool = True):
        self.lock = threading.RLock()
        self.autosync_enabled = autosync_enabled
        self._ledger: Optional[dict] = None
        self._scanned = 0.0
        self.news: deque = deque(maxlen=NEWS_MAX)
        self.last_request = time.monotonic()
        self._painting = threading.Lock()
        self.phone: Optional[dict] = None  # {"url", "kind", "private", "note"} once a route is attached

    def touch(self) -> None:
        self.last_request = time.monotonic()

    def idle_for(self) -> float:
        return time.monotonic() - self.last_request

    # -- ledger / news --

    def ledger(self, force: bool = False) -> dict:
        """Scan usage at most every ``SCAN_EVERY`` seconds and record fresh unlocks as news."""
        with self.lock:
            if force or self._ledger is None or time.monotonic() - self._scanned >= SCAN_EVERY:
                self._ledger = usage.scan()
                self._scanned = time.monotonic()
                st = state.load()
                if st is not None and state.is_sealed(st):
                    self.add_news(hooks.unlock_news(st, state.refresh_unlocks(st, self._ledger, "gui")), "unlock")
            return self._ledger

    def add_news(self, lines: list[str], kind: str = "info") -> None:
        stamp = time.time()
        for line in lines:
            self.news.appendleft({"text": line, "kind": kind, "time": stamp})

    def _creature(self) -> dict:
        st = state.load()
        if st is None:
            raise ApiError("no Promptling hatched yet", 409)
        return st

    # -- reading --

    def phone_view(self) -> dict:
        """How to open the app on a phone: the link and its QR code as SVG."""
        info = self.phone
        if not info or info.get("kind") == "local":
            return {"available": False, "hint": "This app only listens on this computer. Run `promptlings gui "
                    "--share lan` (same Wi-Fi) or install Tailscale to open it on your phone."}
        from promptlings import qr

        return {"available": True, "url": info["url"], "kind": info["kind"], "private": info.get("private", True),
                "note": info.get("note", ""), "svg": qr.svg(info["url"])}

    def summary(self) -> dict:
        ledger = self.ledger()
        if self.autosync_enabled:
            autosync.spawn()
        st = state.load()
        cfg = Config.load()
        incoming = [self._incoming(ch) for ch in autosync.incoming()] if cfg else []
        news = list(self.news) + [{"text": t, "kind": "arena", "time": None} for t in autosync.peek_news()]
        return {
            "creature": self.creature_view(st, ledger) if st else None,
            "arena": {"configured": cfg is not None, "handle": cfg.handle if cfg else None,
                      "incoming": incoming},
            "news": news[:NEWS_MAX],
            "scanned": ledger.get("last_scan", {}),
        }

    def creature_view(self, st: dict, ledger: dict) -> dict:
        d = cli.status_data(st, ledger)
        sp = state.species_of(st)
        skills = {s.id: s for s in sp.skills}
        nxt = d["next_unlock"]
        if nxt:
            nxt = dict(nxt, requirements=[dict(c, text=requirement_text(c)) for c in nxt["best"]])
        tier, tier_color = rarity(d["level"])
        return {
            **d, "next_unlock": nxt, "sealed": state.is_sealed(st),
            "xp_level_start": state.xp_for_level(d["level"]),
            "loadout_names": [skills[i].name for i in d["loadout"] if i in skills],
            "element_color": element_color(sp.element), "rarity": tier, "rarity_color": tier_color,
            "blurb": sp.blurb, "description": st.get("description", ""),
            "base_paint": len(st.get("paint", {})),
            "sprite": sprite(d["appearance"]),
            "ready": [{"id": s.id, "name": s.name, "element": s.element, "kind": s.kind,
                       "mutation": s.mutation, "element_color": element_color(s.element)}
                      for s in state.ready_skills(st, ledger)] if state.is_sealed(st) else [],
        }

    def species(self) -> dict:
        starters = []
        for sp in content.SPECIES.values():
            look = sprites.default_appearance(sp.id)
            starters.append({
                "id": sp.id, "name": sp.name, "element": sp.element, "blurb": sp.blurb,
                "base": sp.base, "palette": sp.palette, "appearance": look,
                "element_color": element_color(sp.element),
                "names": list(interactive.NAME_IDEAS.get(sp.id, ("Buddy",))),
                "moves": [s.name for s in sp.skills if not s.requires and not s.prereqs],
                "sprite": sprite(look),
            })
        return {
            "starters": starters,
            "options": {
                "accessories": content.ACCESSORIES, "eyes": list(content.EYE_STYLES),
                "colors": content.NAMED_COLORS, "max_paint": describe.MAX_PAINT,
                "max_description": describe.MAX_DESCRIPTION, "max_name": state.MAX_NAME_LEN,
                "canvas": describe.CANVAS, "painter": painter.backend(),
            },
            "elements": ELEMENT_COLORS,
        }

    def tree(self) -> dict:
        st = self._creature()
        ledger = self.ledger()
        sp = state.species_of(st)
        since = state.window_start(st)
        by_id = {s.id: s for s in sp.skills}
        loadout = [s.id for s in state.loadout(st)]
        nodes = []
        for p in state.progress(st, ledger):
            skill = by_id[p["id"]]
            hidden = p["secret"] and not p["unlocked"]
            alts = []
            for alt in skill.requires:
                conds = []
                for family, metric, need in alt:
                    have = usage.metric_for_family(ledger, family, metric, since)
                    c = {"family": family, "metric": metric, "have": have, "need": need,
                         "pct": min(100, int(100 * have / need)) if need else 100}
                    conds.append(dict(c, text=requirement_text(c)))
                alts.append(conds)
            nodes.append({
                **p, "hidden": hidden,
                "name": "???" if hidden else p["name"],
                "kind_label": _KIND_LABEL.get(skill.kind, skill.kind),
                "power": None if hidden else skill.power, "accuracy": None if hidden else skill.accuracy,
                "effects": [] if hidden else effect_text(skill.effect),
                "flavor": ("A secret skill. Hint: it has something to do with "
                           + " and ".join(sorted({models.FAMILY_LABELS.get(c["family"], c["family"])
                                                  for alt in alts for c in alt})) + "."
                           ) if hidden else skill.flavor,
                "mutation": None if hidden else p["mutation"],
                "element_color": element_color(skill.element if not hidden else "glitch"),
                "requirements": [] if hidden else alts,
                "prereq_names": [by_id[i].name for i in p["prereqs"] if i in by_id],
                "active": skill.kind in state.ACTIVE_KINDS, "in_loadout": p["id"] in loadout,
            })
        return {"species": sp.id, "element": sp.element, "nodes": nodes, "loadout": loadout,
                "max_loadout": state.MAX_LOADOUT, "branches": [list(b) for b in cli.BRANCHES]}

    def usage(self, days: int) -> dict:
        ledger = self.ledger()
        days = max(1, min(366, days))
        today = date.today()
        since = today - timedelta(days=days - 1)
        per_day = ledger.get("days", {})
        series = []
        for i in range(days):
            day = (since + timedelta(days=i)).isoformat()
            series.append({"date": day, "models": per_day.get(day, {})})
        totals = usage.totals(ledger, since)
        order = sorted(totals, key=lambda m: (totals[m]["output"], totals[m]["input"]), reverse=True)
        return {"days": days, "since": since.isoformat(), "metrics": list(usage.METRICS),
                "models": order, "totals": totals, "all_time": usage.totals(ledger), "series": series}

    # -- creature actions --

    def hatch(self, body: dict) -> dict:
        with self.lock:
            old = state.load()
            if old is not None and state.is_sealed(old):
                raise ApiError(f"you already have {old['name']}; reset first to hatch a new one", 409)
            species = _str(body, "species", 20) or ""
            st = state.hatch(species.lower(), _str(body, "name", 100) or "")
            return self.creature_view(st, self.ledger())

    def _look_kwargs(self, body: dict) -> tuple[dict, describe.Interpretation]:
        desc = _str(body, "description", describe.MAX_DESCRIPTION * 2)
        words = describe.interpret(desc) if desc else describe.Interpretation()
        colors = dict(words.colors)
        if "eyes" in colors:
            colors["eyes_color"] = colors.pop("eyes")
        colors.update({k: v for k in _PALETTE_KEYS if (v := _str(body, k, 30))})
        eyes = _str(body, "eyes", 20)
        remove = _strs(body, "remove")
        kwargs = dict(name=_str(body, "name", 100) or words.name, eyes=eyes or words.eyes,
                      add=[*(a for a in words.accessories if a not in remove), *_strs(body, "add")], remove=remove,
                      reset=bool(body.get("reset")), description=desc if desc is not None else (
                          "" if body.get("reset") else None),
                      paint=_paint(body.get("paint")), clear_paint=bool(body.get("clear_paint")), **colors)
        return kwargs, words

    def preview(self, body: dict) -> dict:
        """Render a look without changing anything."""
        if isinstance(body.get("appearance"), dict):
            look = body["appearance"]
            return {"sprite": sprite(look)}
        st = copy.deepcopy(self._creature())
        kwargs, words = self._look_kwargs(body)
        state.apply_customization(st, **kwargs)
        return self._look_result(st, words)

    def _look_result(self, st: dict, words: describe.Interpretation) -> dict:
        look = state.appearance(st)
        return {"sprite": sprite(look), "base": sprite(dict(look, paint={}), frames=1),
                "appearance": look, "applied": words.applied(), "leftover": words.leftover,
                "paint_count": len(look["paint"]), "name": st["name"]}

    def paint(self, body: dict) -> dict:
        """Paint the description's leftover details with the local agent CLI (takes a few seconds)."""
        tool = painter.backend()
        if tool is None:
            raise ApiError("automatic painting needs the Claude Code or Codex CLI on this computer", 501)
        st = copy.deepcopy(self._creature())
        kwargs, words = self._look_kwargs(dict(body, paint=None, clear_paint=True))
        state.apply_customization(st, **kwargs)
        details = _str(body, "details", describe.MAX_DESCRIPTION) or words.leftover
        if not details:
            return {"paint": {}, "details": "", "backend": tool}
        if not self._painting.acquire(blocking=False):
            raise ApiError("already painting; one moment", 429)
        try:
            pixels = painter.paint(state.appearance(st), details, tool)
        except painter.PaintError as e:
            raise ApiError(str(e), 502) from None
        finally:
            self._painting.release()
        return {"paint": {k: v for k, v in pixels.items() if v}, "details": details, "backend": tool}

    def customize(self, body: dict) -> dict:
        with self.lock:
            st = self._creature()
            kwargs, words = self._look_kwargs(body)
            state.customize(st, **kwargs)
            return self._look_result(st, words)

    def seal(self, body: dict) -> dict:
        with self.lock:
            st = self._creature()
            state.seal(st)
            self.add_news([f"{st['name']} hatched and its look is locked in. Welcome to Promptlings!"], "hatch")
            return self.creature_view(st, self.ledger())

    def reset(self, body: dict) -> dict:
        with self.lock:
            st = state.load()
            released = state.reset()
            if released:
                hooks.allow_onboarding()
                self.news.clear()
            return {"released": released, "name": st["name"] if st else None}

    def learn(self, body: dict) -> dict:
        with self.lock:
            st = self._creature()
            if not state.is_sealed(st):
                raise ApiError("finish hatching first", 409)
            try:
                skill = state.learn(st, self.ledger(), _str(body, "id", 80) or "")
            except ValueError as e:
                raise ApiError(str(e)) from None
            extra = f" (+ {skill.mutation.replace('_', ' ')})" if skill.mutation else ""
            self.add_news([f"{st['name']} learned {skill.name}!{extra}"], "unlock")
            return {"learned": skill.id, "name": skill.name, "creature": self.creature_view(st, self.ledger())}

    def loadout(self, body: dict) -> dict:
        with self.lock:
            st = self._creature()
            state.set_loadout(st, _strs(body, "ids"))
            return {"loadout": [s.id for s in state.loadout(st)]}

    # -- arena --

    def arena_view(self) -> dict:
        cfg = Config.load()
        if cfg is None:
            return {"configured": False, "default_handle": cli_arena.default_handle()}
        ar = arena.Arena(arena.open_transport(cfg), cfg.handle)
        stamp = arena.read_json(paths.home() / "arena-sync.json") or {}
        trainers = []
        if ar.root.is_dir():
            for handle, card in ar.trainers().items():
                trainers.append(self._card(handle, card, me=handle == cfg.handle))
        mine = sorted(ar.mine(), key=lambda c: c.created, reverse=True) if ar.root.is_dir() else []
        incoming, outgoing, history = [], [], []
        for ch in mine:
            if ch.defender == cfg.handle and ch.status == "pending":
                incoming.append(self._incoming(ch))
            elif ch.challenger == cfg.handle and ch.status in ("pending", "awaiting_reveal", "ready"):
                outgoing.append({"id": ch.id, "to": ch.defender, "status": ch.status,
                                 "label": cli_arena.STATUS_LABEL.get(ch.status, ch.status),
                                 "created": ch.data.get("created")})
            rec = ch.record or {}
            result = None
            if rec.get("result") in ("fought", "forfeit"):
                result = "won" if rec.get("winner") == cfg.handle else "lost"
            history.append({"id": ch.id, "role": "challenger" if ch.challenger == cfg.handle else "defender",
                            "opponent": ch.opponent(cfg.handle), "status": ch.status,
                            "label": cli_arena.STATUS_LABEL.get(ch.status, ch.status), "result": result,
                            "created": ch.data.get("created"),
                            "replay": isinstance(rec.get("battle"), dict),
                            "note": clean_text(rec.get("note"), 200)})
        return {"configured": True, "transport": cfg.transport, "location": cfg.location,
                "handle": cfg.handle, "sync_interval": cfg.sync_interval,
                "last_sync": stamp.get("started"), "trainers": trainers,
                "incoming": incoming, "outgoing": outgoing, "history": history}

    def _incoming(self, ch: arena.Challenge) -> dict:
        card = ch.data.get("challenger_card")
        return {"id": ch.id, "from": ch.challenger, "created": ch.data.get("created"),
                "message": clean_text(ch.data.get("message"), arena.MESSAGE_MAX),
                "card": self._card(ch.challenger, card if isinstance(card, dict) else {})}

    @staticmethod
    def _card(handle: str, card: dict, me: bool = False) -> dict:
        line = cli_arena.card_line(card)
        app = card.get("appearance") if isinstance(card.get("appearance"), dict) else {}
        app = app if app.get("species") else {"species": str(card.get("species") or "emberkit")}
        element = clean_text(card.get("element"), 10)
        rec = card.get("record") if isinstance(card.get("record"), dict) else {}
        return {"handle": handle, "me": me, "name": line["creature"],
                "species_name": _species_name(card.get("species")), "element": element,
                "element_color": element_color(element), "level_band": line["level"],
                "wins": rec.get("wins", 0) if isinstance(rec.get("wins"), int) else 0,
                "losses": rec.get("losses", 0) if isinstance(rec.get("losses"), int) else 0,
                "record": line["record"], "power": line["power"], "mutations": line["mutations"],
                "skill_count": card.get("skill_count") if isinstance(card.get("skill_count"), int) else None,
                "sprite": sprite(app)}

    def arena_setup(self, body: dict) -> dict:
        with self.lock:
            git, folder = _str(body, "git", 500), _str(body, "dir", 1000)
            if bool(git) == bool(folder):
                raise ApiError("give either a git URL or a shared folder")
            cli_arena.setup(git, folder, _str(body, "handle", 40))
            return self.arena_view()

    def arena_sync(self, body: dict) -> dict:
        with self.lock:
            try:
                news, waiting = cli_arena.sync(self.ledger())
            except autosync.Busy:
                raise ApiError("another sync is running right now; try again in a moment", 409) from None
            self.add_news(news, "arena")
            return {"news": news, "waiting": len(waiting), "arena": self.arena_view()}

    def challenge(self, body: dict) -> dict:
        with self.lock:
            ch = cli_arena.challenge(self.ledger(), _str(body, "handle", 40) or "",
                                     _str(body, "message", arena.MESSAGE_MAX) or "")
            return {"id": ch.id}

    def accept(self, body: dict) -> dict:
        with self.lock:
            ch = cli_arena.accept(self.ledger(), _str(body, "id", 40) or "")
            return {"id": ch.id, "status": ch.status}

    def decline(self, body: dict) -> dict:
        with self.lock:
            ch = cli_arena.decline(_str(body, "id", 40) or "")
            return {"id": ch.id, "status": ch.status}

    # -- battles --

    def wild(self, body: dict) -> dict:
        level = body.get("level")
        if level is not None and (not isinstance(level, int) or not 1 <= level <= state.MAX_LEVEL):
            raise ApiError(f"level must be 1-{state.MAX_LEVEL}")
        with self.lock:
            fid, fight = cli_arena.wild(self.ledger(), level)
            return {"id": fid, **_battle_row(fid, fight, "wild", None)}

    def battles(self) -> dict:
        rows = []
        for path in cli_arena.wild_dir().glob("wild-*.json"):
            fight = arena.read_json(path)
            if fight and cli_arena.WILD_ID_RE.match(path.stem):
                rows.append(_battle_row(path.stem, fight, "wild", None, path.stat().st_mtime))
        cfg = Config.load()
        if cfg is not None:
            root = arena.open_transport(cfg).root / "battles"
            for path in root.glob("*.json") if root.is_dir() else ():
                rec = arena.read_json(path)
                if (not rec or not arena.ID_RE.match(path.stem) or not isinstance(rec.get("battle"), dict)
                        or cfg.handle not in (rec.get("challenger"), rec.get("defender"))):
                    continue
                rows.append(_battle_row(path.stem, rec["battle"], "arena", rec.get("winner") == cfg.handle,
                                        path.stat().st_mtime))
        rows.sort(key=lambda r: r["time"], reverse=True)
        return {"battles": rows}

    def replay_html(self, fid: str) -> str:
        if not (cli_arena.WILD_ID_RE.match(fid) or arena.ID_RE.match(fid)):
            raise ApiError("bad battle id", 404)
        return replay.html(cli_arena.load_fight(fid))


def _side(snap: object) -> dict:
    snap = snap if isinstance(snap, dict) else {}
    return {"name": clean_text(snap.get("name") or "?", 24), "trainer": clean_text(snap.get("trainer"), 32),
            "species_name": _species_name(snap.get("species")), "element": clean_text(snap.get("element"), 10),
            "level": snap.get("level") if isinstance(snap.get("level"), int) else None,
            "sprite": sprite(replay.snapshot_appearance(snap), frames=1)}


def _battle_row(fid: str, fight: dict, kind: str, won: Optional[bool], mtime: Optional[float] = None) -> dict:
    if won is None:  # wild: "a" is always me
        won = fight.get("winner") == "a"
    return {"id": fid, "kind": kind, "won": won, "rounds": fight.get("rounds"),
            "time": mtime or time.time(), "a": _side(fight.get("a")), "b": _side(fight.get("b"))}
