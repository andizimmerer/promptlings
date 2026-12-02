import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from promptlings import arena, autosync, hooks, state


class AutosyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {
            "PROMPTLINGS_HOME": str(root / "home"),
            "CLAUDE_CONFIG_DIR": str(root / "claude"),
            "CODEX_HOME": str(root / "codex"),
        })
        self.env.start()
        self.share = root / "share"
        for d in arena.DIRS:
            (self.share / d).mkdir(parents=True)
        self.cfg = arena.Config("dir", str(self.share), "mira", 300)
        self.cfg.save()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def test_spawn_is_throttled(self):
        with mock.patch("subprocess.Popen") as popen:
            self.assertTrue(autosync.spawn())
            self.assertFalse(autosync.spawn())
            self.assertEqual(popen.call_count, 1)
            args = popen.call_args[0][0]
            self.assertEqual(args[-3:], ["arena", "sync", "--background"])
            self.assertTrue(popen.call_args[1]["start_new_session"])

    def test_spawn_needs_arena(self):
        arena.Config.path().unlink()
        with mock.patch("subprocess.Popen") as popen:
            self.assertFalse(autosync.spawn())
            popen.assert_not_called()

    def test_interval_env_override(self):
        with mock.patch.dict(os.environ, {"PROMPTLINGS_SYNC_INTERVAL": "0"}), \
                mock.patch("subprocess.Popen") as popen:
            autosync.spawn()
            autosync.spawn()
            self.assertEqual(popen.call_count, 2)

    def test_lock_is_exclusive_and_recovers_from_stale(self):
        with autosync.lock():
            with self.assertRaises(autosync.Busy):
                with autosync.lock():
                    pass
        lock = autosync._file("arena-sync.lock")
        lock.write_text("123")
        old = time.time() - autosync.LOCK_STALE - 5
        os.utime(lock, (old, old))
        with autosync.lock():
            pass
        self.assertFalse(lock.exists())

    def test_news_queue(self):
        self.assertEqual(autosync.pop_news(), [])
        autosync.push_news(["a"])
        autosync.push_news(["b"])
        self.assertEqual(autosync.pop_news(), ["a", "b"])
        self.assertEqual(autosync.pop_news(), [])

    def _incoming_challenge(self, cid="20261202-abcdef12"):
        data = {"id": cid, "from": "andi", "to": "mira", "created": arena._iso(arena.utcnow()),
                "message": "your rock is mid", "commitment": "x" * 64,
                "challenger_card": {"name": "Blaze", "species": "emberkit", "element": "ember",
                                    "level_band": "10-14", "record": {"wins": 1, "losses": 0},
                                    "power_rumor": 700, "appearance": {"mutations": ["spiky_tail"]}}}
        (self.share / "challenges" / f"{cid}.json").write_text(json.dumps(data))
        return cid

    def test_unasked_challenges_announced_once(self):
        cid = self._incoming_challenge()
        first = autosync.take_unasked()
        self.assertEqual([c.id for c in first], [cid])
        self.assertEqual(autosync.take_unasked(), [])
        info = autosync.describe(first[0])
        self.assertEqual(info["from"], "andi")
        self.assertIn("spiky tail", info["mutations"])

    def test_prompt_hook_popup_then_silence(self):
        state.hatch("pebblop", "Granite", handle="mira")
        cid = self._incoming_challenge()
        with mock.patch("subprocess.Popen"):
            with mock.patch("builtins.print") as out:
                hooks.run("prompt-submit", "json")
            payload = json.loads(out.call_args[0][0])
            ctx = payload["hookSpecificOutput"]["additionalContext"]
            self.assertEqual(payload["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
            self.assertIn("AskUserQuestion", ctx)
            self.assertIn(f"promptlings accept {cid}", ctx)
            self.assertIn("untrusted", ctx)
            self.assertIn("challenges you", payload["systemMessage"])
            with mock.patch("builtins.print") as out:
                hooks.run("prompt-submit", "json")
            out.assert_not_called()

    def test_prompt_hook_reports_background_results(self):
        state.hatch("pebblop", "Granite", handle="mira")
        autosync.push_news(["20261202-abcdef12: you WON against andi.\n    replay: /x.html"])
        with mock.patch("subprocess.Popen"), mock.patch("builtins.print") as out:
            hooks.run("prompt-submit", "text")
        text = out.call_args[0][0]
        self.assertIn("you WON against andi", text)
        self.assertIn("replay: /x.html", text)


if __name__ == "__main__":
    unittest.main()
