from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

from promptlings import usage

TS = "2026-11-20T12:00:00.000Z"


def claude_line(mid: str, req: str = "req_1", model: str = "claude-opus-5-5", inp: int = 10,
                out: int = 100, cc: int = 1000, cr: int = 5000, ts: str = TS) -> str:
    return json.dumps({
        "type": "assistant", "timestamp": ts, "requestId": req,
        "message": {"id": mid, "model": model, "role": "assistant", "usage": {
            "input_tokens": inp, "cache_creation_input_tokens": cc,
            "cache_read_input_tokens": cr, "output_tokens": out}},
    }) + "\n"


def codex_turn(model: str, ts: str = TS) -> str:
    return json.dumps({"timestamp": ts, "type": "turn_context", "payload": {"model": model}}) + "\n"


def codex_tokens(inp: int, cached: int, out: int, total: int | None = None, ts: str = TS) -> str:
    last = {"input_tokens": inp, "cached_input_tokens": cached, "output_tokens": out,
            "reasoning_output_tokens": 7, "total_tokens": inp + out}
    info = {"last_token_usage": last, "total_token_usage": {"total_tokens": total or inp + out}}
    return json.dumps({"timestamp": ts, "type": "event_msg",
                       "payload": {"type": "token_count", "info": info}}) + "\n"


CODEX_NULL = json.dumps({"timestamp": TS, "type": "event_msg",
                         "payload": {"type": "token_count", "info": None}}) + "\n"


class UsageTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        env = {"PROMPTLINGS_HOME": str(self.tmp / "home"),
               "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"),
               "CODEX_HOME": str(self.tmp / "codex")}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.claude = self.tmp / "claude" / "projects" / "proj"
        self.claude.mkdir(parents=True)
        self.codex = self.tmp / "codex" / "sessions" / "2026" / "11" / "20"
        self.codex.mkdir(parents=True)

    def write(self, path: Path, text: str, mode: str = "w") -> None:
        with open(path, mode, encoding="utf-8") as f:
            f.write(text)

    def totals(self) -> dict:
        return usage.totals(usage.scan())


class ClaudeScanTest(UsageTestCase):
    def test_metrics_and_dedupe(self) -> None:
        self.write(self.claude / "a.jsonl",
                   claude_line("m1") + claude_line("m1") + claude_line("m2", req="r2")
                   + claude_line("m3", model="<synthetic>") + "not json\n")
        t = self.totals()
        self.assertEqual(list(t), ["claude-opus-5-5"])
        self.assertEqual(t["claude-opus-5-5"],
                         {"input": 2 * 6010, "output": 200, "cache_read": 10000, "messages": 2})

    def test_incremental_append_and_dedupe_across_reads(self) -> None:
        f = self.claude / "a.jsonl"
        self.write(f, claude_line("m1"))
        self.assertEqual(self.totals()["claude-opus-5-5"]["messages"], 1)
        self.write(f, claude_line("m1") + claude_line("m2", req="r2"), "a")
        self.assertEqual(self.totals()["claude-opus-5-5"]["messages"], 2)
        self.assertEqual(self.totals()["claude-opus-5-5"]["messages"], 2)  # idempotent rescan

    def test_partial_line_waits_for_newline(self) -> None:
        f = self.claude / "a.jsonl"
        line = claude_line("m1")
        self.write(f, line[:40])
        self.assertEqual(self.totals(), {})
        self.write(f, line[40:], "a")
        self.assertEqual(self.totals()["claude-opus-5-5"]["messages"], 1)

    def test_truncated_file_replaces_contribution(self) -> None:
        f = self.claude / "a.jsonl"
        self.write(f, claude_line("m1") + claude_line("m2", req="r2"))
        self.assertEqual(self.totals()["claude-opus-5-5"]["messages"], 2)
        self.write(f, claude_line("m9", out=1))
        t = self.totals()["claude-opus-5-5"]
        self.assertEqual((t["messages"], t["output"]), (1, 1))

    def test_rewritten_file_with_new_head_is_rescanned(self) -> None:
        f = self.claude / "a.jsonl"
        self.write(f, claude_line("m1"))
        self.totals()
        self.write(f, claude_line("x1", out=1) + claude_line("x2", req="r2", out=1))
        t = self.totals()["claude-opus-5-5"]
        self.assertEqual((t["messages"], t["output"]), (2, 2))

    def test_deleted_file_keeps_contribution(self) -> None:
        f = self.claude / "a.jsonl"
        self.write(f, claude_line("m1"))
        self.totals()
        f.unlink()
        self.assertEqual(self.totals()["claude-opus-5-5"]["messages"], 1)

    def test_unchanged_scan_does_not_rewrite_ledger(self) -> None:
        self.write(self.claude / "a.jsonl", claude_line("m1"))
        usage.scan()
        mtime = usage.ledger_path().stat().st_mtime_ns
        ledger = usage.scan()
        self.assertEqual(ledger["last_scan"]["changed"], 0)
        self.assertEqual(usage.ledger_path().stat().st_mtime_ns, mtime)


class CodexScanTest(UsageTestCase):
    def test_model_from_turn_context_and_null_info(self) -> None:
        self.write(self.codex / "rollout-2026-11-20-abc.jsonl",
                   codex_tokens(50, 10, 5) + CODEX_NULL + codex_turn("gpt-5.5-codex")
                   + codex_tokens(1000, 800, 30) + codex_tokens(1000, 800, 30)  # repeated event
                   + codex_tokens(2000, 1500, 40, total=9999))
        t = self.totals()
        self.assertEqual(t["codex-unknown"]["messages"], 1)
        self.assertEqual(t["gpt-5.5-codex"],
                         {"input": 3000, "output": 70, "cache_read": 2300, "messages": 2})

    def test_model_persists_across_incremental_reads(self) -> None:
        f = self.codex / "rollout-x.jsonl"
        self.write(f, codex_turn("gpt-5.5"))
        self.totals()
        self.write(f, codex_tokens(100, 0, 10), "a")
        self.assertIn("gpt-5.5", self.totals())

    def test_archived_sessions_are_scanned(self) -> None:
        archived = self.tmp / "codex" / "archived_sessions"
        archived.mkdir()
        self.write(archived / "rollout-old.jsonl", codex_turn("gpt-5") + codex_tokens(10, 0, 1))
        self.assertEqual(self.totals()["gpt-5"]["messages"], 1)

    @unittest.skipUnless(shutil.which("zstd"), "zstd not installed")
    def test_compressed_rollout_replaces_plain_without_double_count(self) -> None:
        plain = self.codex / "rollout-z.jsonl"
        self.write(plain, codex_turn("gpt-5") + codex_tokens(10, 0, 1))
        self.totals()
        self.write(plain, codex_tokens(20, 0, 2, total=99), "a")
        subprocess.run(["zstd", "-q", "--rm", str(plain)], check=True)
        t = self.totals()
        self.assertEqual(t["gpt-5"]["messages"], 2)
        self.assertEqual(self.totals()["gpt-5"]["messages"], 2)


class QueryTest(unittest.TestCase):
    LEDGER = {"days": {
        "2026-11-01": {"claude-opus-5-5": {"input": 10, "output": 1, "cache_read": 0, "messages": 1}},
        "2026-11-02": {"claude-sonnet-5-5": {"input": 20, "output": 2, "cache_read": 0, "messages": 1},
                       "gpt-5.5-codex": {"input": 40, "output": 4, "cache_read": 0, "messages": 1}},
    }}

    def test_family_metrics_and_since(self) -> None:
        mf = usage.metric_for_family
        self.assertEqual(mf(self.LEDGER, "claude", "output"), 3)
        self.assertEqual(mf(self.LEDGER, "any", "input"), 70)
        self.assertEqual(mf(self.LEDGER, "openai", "output"), 4)
        self.assertEqual(mf(self.LEDGER, "claude", "active_days"), 2)
        self.assertEqual(mf(self.LEDGER, "opus", "active_days"), 1)
        self.assertEqual(mf(self.LEDGER, "claude", "output", date(2026, 11, 2)), 2)
        self.assertEqual(set(usage.totals(self.LEDGER, date(2026, 11, 2))),
                         {"claude-sonnet-5-5", "gpt-5.5-codex"})


if __name__ == "__main__":
    unittest.main()
