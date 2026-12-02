"""Token ledger built incrementally from Claude Code and Codex session logs.

``ledger.json`` (in ``paths.home()``) looks like::

    {"version": 1,
     "files": {key: {"path", "offset", "size", "mtime", "head", "head_len",
                     "model", "keys", "last_total", "sealed",
                     "days": {day: {model: {metric: int}}}}},
     "days": {day: {model: {metric: int}}},      # sum over all files
     "last_scan": {"files", "changed", "seconds", "at"}}

Each file keeps its own contribution, so a truncated or rewritten file simply
replaces it, and a deleted log keeps counting (Claude Code prunes old logs).
Only complete lines (ending in ``\\n``) are consumed.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Optional

from promptlings import models, paths

LEDGER_VERSION = 1
METRICS = ("input", "output", "cache_read", "messages")
FAMILY_METRICS = METRICS + ("active_days",)
KEEP_KEYS = 16  # dedupe keys remembered per file across incremental reads
HEAD_BYTES = 256  # fingerprint used to detect rewritten files
CODEX_UNKNOWN = "codex-unknown"

Buckets = dict  # {day: {model: {metric: int}}}


# ---- persistence ---------------------------------------------------------


def ledger_path() -> Path:
    return paths.home() / "ledger.json"


def empty_ledger() -> dict:
    return {"version": LEDGER_VERSION, "files": {}, "days": {}, "last_scan": {}}


def load_ledger() -> dict:
    """Read the ledger, returning an empty one if missing or unreadable."""
    try:
        data = json.loads(ledger_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return empty_ledger()
    if not isinstance(data, dict) or data.get("version") != LEDGER_VERSION:
        return empty_ledger()
    for k, v in empty_ledger().items():
        data.setdefault(k, v)
    return data


def write_json_atomic(path: Path, data: object) -> None:
    """Write JSON via a temp file + ``os.replace`` so readers never see half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data, separators=(",", ":")), encoding="utf-8")
    os.replace(tmp, path)


def save_ledger(ledger: dict) -> None:
    write_json_atomic(ledger_path(), ledger)


# ---- scanning ------------------------------------------------------------


def scan(ledger: Optional[dict] = None, save: bool = True) -> dict:
    """Fold new log lines into the ledger (loaded from disk if not given)."""
    started = time.monotonic()
    ledger = ledger if ledger is not None else load_ledger()
    files = ledger["files"]
    seen = changed = 0
    for key, path, kind in _sources():
        seen += 1
        try:
            if _update_entry(files, key, path, kind):
                changed += 1
        except OSError:
            continue  # vanished or unreadable mid-scan; retry next time
    first = not ledger["last_scan"]
    if changed:
        ledger["days"] = _merge(e["days"] for e in files.values())
    ledger["last_scan"] = {
        "files": seen, "changed": changed,
        "seconds": round(time.monotonic() - started, 3), "at": int(time.time()),
    }
    if save and (changed or first):
        save_ledger(ledger)
    return ledger


def _sources() -> Iterator[tuple[str, Path, str]]:
    """Yield ``(ledger key, path, kind)`` for every log file we understand."""
    root = paths.claude_projects_dir()
    if root.is_dir():
        for p in sorted(root.rglob("*.jsonl")):
            yield f"claude:{p}", p, "claude"
    for root in (paths.codex_sessions_dir(), paths.codex_archived_dir()):
        if not root.is_dir():
            continue
        for p in sorted(root.rglob("rollout-*.jsonl*")):
            if p.name.endswith(".jsonl"):
                yield f"codex:{p.name[:-len('.jsonl')]}", p, "codex"
            elif p.name.endswith(".jsonl.zst"):
                yield f"codex:{p.name[:-len('.jsonl.zst')]}", p, "codex-zst"


def _new_entry(path: Path) -> dict:
    return {"path": str(path), "offset": 0, "size": 0, "mtime": 0.0, "head": "",
            "head_len": 0, "model": None, "keys": [], "last_total": None,
            "sealed": False, "days": {}}


def _reset(entry: dict) -> None:
    path = entry["path"]
    entry.clear()
    entry.update(_new_entry(Path(path)))


def _update_entry(files: dict, key: str, path: Path, kind: str) -> bool:
    """Bring one file's contribution up to date. Returns True if it changed."""
    entry = files.get(key)
    if entry is not None and entry.get("sealed"):
        return False  # a compressed rollout is final
    st = path.stat()
    if entry is not None and entry["path"] == str(path) and \
            entry["size"] == st.st_size and entry["mtime"] == st.st_mtime:
        return False
    if kind == "codex-zst":
        return _ingest_compressed(files, key, path, st)
    entry = files.setdefault(key, _new_entry(path))
    _ingest_plain(entry, path, kind)
    entry.update(path=str(path), size=st.st_size, mtime=st.st_mtime)
    return True


def _ingest_plain(entry: dict, path: Path, kind: str) -> None:
    with open(path, "rb") as f:
        size = os.fstat(f.fileno()).st_size
        if size < entry["offset"] or not _head_matches(f, entry):
            _reset(entry)
        f.seek(entry["offset"])
        reader = _LineProcessor(entry, kind)
        for line in f:
            if not line.endswith(b"\n"):
                break  # partial line still being written
            entry["offset"] += len(line)
            reader.feed(line)
        reader.finish()
        f.seek(0)
        head = f.read(HEAD_BYTES)
    entry["head"], entry["head_len"] = _digest(head), len(head)


def _ingest_compressed(files: dict, key: str, path: Path, st: os.stat_result) -> bool:
    data = _zstd_decompress(path)
    if data is None:
        return False  # no decoder available: keep whatever the .jsonl gave us
    entry = files.setdefault(key, _new_entry(path))
    _reset(entry)
    reader = _LineProcessor(entry, "codex")
    for line in data.splitlines(keepends=True):
        if line.endswith(b"\n"):
            reader.feed(line)
    reader.finish()
    entry.update(path=str(path), size=st.st_size, mtime=st.st_mtime,
                 offset=len(data), sealed=True)
    return True


def _zstd_decompress(path: Path) -> Optional[bytes]:
    try:
        from compression import zstd  # type: ignore[import-not-found]  # Python 3.14+
    except ImportError:
        zstd = None
    try:
        if zstd is not None:
            return zstd.decompress(path.read_bytes())
        exe = shutil.which("zstd")
        if exe is None:
            return None
        proc = subprocess.run([exe, "-dc", str(path)], capture_output=True, timeout=60)
        return proc.stdout if proc.returncode == 0 else None
    except Exception:  # corrupt archive, timeout, ...: skip silently
        return None


def _head_matches(f, entry: dict) -> bool:
    if not entry["head_len"]:
        return True
    f.seek(0)
    return _digest(f.read(entry["head_len"])) == entry["head"]


def _digest(data: bytes) -> str:
    return hashlib.sha1(data).hexdigest()


class _LineProcessor:
    """Parses log lines of one file and adds their usage to ``entry["days"]``."""

    def __init__(self, entry: dict, kind: str) -> None:
        self.entry = entry
        self.kind = kind
        self.keys = list(entry["keys"])
        self.key_set = set(self.keys)

    def feed(self, line: bytes) -> None:
        if self.kind == "claude":
            if b'"usage"' in line:
                self._claude(_loads(line))
        elif b'"turn_context"' in line or b'"token_count"' in line:
            self._codex(_loads(line))

    def finish(self) -> None:
        self.entry["keys"] = self.keys[-KEEP_KEYS:]

    def _claude(self, d: Optional[dict]) -> None:
        msg = d.get("message") if d else None
        if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
            return
        model = msg.get("model")
        if model in models.IGNORED_MODELS or not isinstance(model, str):
            return
        if msg.get("id"):
            key = f"{msg['id']}|{d.get('requestId')}"
            if key in self.key_set:
                return
            self.keys.append(key)
            self.key_set.add(key)
        u = msg["usage"]
        cache_read = _int(u.get("cache_read_input_tokens"))
        _add(self.entry["days"], _day(d.get("timestamp")), model, {
            "input": _int(u.get("input_tokens")) + _int(u.get("cache_creation_input_tokens")) + cache_read,
            "output": _int(u.get("output_tokens")),
            "cache_read": cache_read,
            "messages": 1,
        })

    def _codex(self, d: Optional[dict]) -> None:
        payload = d.get("payload") if d else None
        if not isinstance(payload, dict):
            return
        if d.get("type") == "turn_context":
            if isinstance(payload.get("model"), str) and payload["model"]:
                self.entry["model"] = payload["model"]
            return
        if d.get("type") != "event_msg" or payload.get("type") != "token_count":
            return
        info = payload.get("info")
        if not isinstance(info, dict) or not isinstance(info.get("last_token_usage"), dict):
            return
        total = info.get("total_token_usage")
        if total is not None and total == self.entry["last_total"]:
            return  # repeated event (e.g. only rate limits changed)
        self.entry["last_total"] = total
        u = info["last_token_usage"]
        _add(self.entry["days"], _day(d.get("timestamp")), self.entry["model"] or CODEX_UNKNOWN, {
            "input": _int(u.get("input_tokens")),  # already includes cached input
            "output": _int(u.get("output_tokens")),  # already includes reasoning
            "cache_read": _int(u.get("cached_input_tokens")),
            "messages": 1,
        })


def _loads(line: bytes) -> Optional[dict]:
    try:
        d = json.loads(line)
    except ValueError:
        return None
    return d if isinstance(d, dict) else None


def _int(v: object) -> int:
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def _day(ts: object) -> str:
    """Local calendar date of an ISO UTC timestamp (today if unparseable)."""
    try:
        dt = datetime.strptime(str(ts)[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return date.today().isoformat()
    return dt.replace(tzinfo=timezone.utc).astimezone().date().isoformat()


def _add(days: Buckets, day: str, model: str, metrics: dict) -> None:
    bucket = days.setdefault(day, {}).setdefault(model, dict.fromkeys(METRICS, 0))
    for k, v in metrics.items():
        bucket[k] = bucket.get(k, 0) + v


def _merge(parts: Iterable[Buckets]) -> Buckets:
    out: Buckets = {}
    for days in parts:
        for day, per_model in days.items():
            for model, metrics in per_model.items():
                _add(out, day, model, metrics)
    return out


# ---- queries -------------------------------------------------------------


def _days_since(ledger: dict, since: Optional[date]) -> Iterator[tuple[str, dict]]:
    floor = since.isoformat() if since else ""
    for day, per_model in ledger.get("days", {}).items():
        if day >= floor:
            yield day, per_model


def totals(ledger: dict, since: Optional[date] = None) -> dict[str, dict[str, int]]:
    """Per-model sums of every metric from ``since`` (inclusive) onward."""
    out: dict[str, dict[str, int]] = {}
    for _, per_model in _days_since(ledger, since):
        for model, metrics in per_model.items():
            bucket = out.setdefault(model, dict.fromkeys(METRICS, 0))
            for k in METRICS:
                bucket[k] += metrics.get(k, 0)
    return out


def metric_for_family(ledger: dict, family: str, metric: str,
                      since: Optional[date] = None) -> int:
    """Sum of ``metric`` over models in ``family``; ``active_days`` counts days with usage."""
    if metric == "active_days":
        return sum(
            1 for _, per_model in _days_since(ledger, since)
            if any(models.in_family(m, family) and any(v.values()) for m, v in per_model.items())
        )
    return sum(
        metrics.get(metric, 0)
        for model, metrics in totals(ledger, since).items()
        if models.in_family(model, family)
    )
