from __future__ import annotations

import io
import json
import re
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from promptlings import cli

TS = "2026-11-20T12:00:00.000Z"


def run(*argv: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(io.StringIO()):
        code = cli.main(list(argv))
    return code, out.getvalue()


class CliTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        env = {"PROMPTLINGS_HOME": str(self.tmp / "home"), "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"),
               "CODEX_HOME": str(self.tmp / "codex"), "USER": "tester"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        proj = self.tmp / "claude" / "projects" / "p"
        proj.mkdir(parents=True)
        line = {"type": "assistant", "timestamp": TS, "requestId": "r1",
                "message": {"id": "m1", "model": "claude-opus-5-5",
                            "usage": {"input_tokens": 5, "output_tokens": 70_000}}}
        (proj / "s.jsonl").write_text(json.dumps(line) + "\n", encoding="utf-8")

    def hatch(self) -> None:
        self.assertEqual(run("hatch", "emberkit", "--name", "Blaze")[0], 0)

    def test_not_hatched(self) -> None:
        code, out = run("status")
        self.assertEqual(code, 1)
        self.assertIn("hatch", out)
        self.assertEqual(run("species")[0], 0)

    def test_onboarding_seal_and_reset(self) -> None:
        self.hatch()
        self.assertEqual(run("hatch", "pebblop", "--name", "Rocky")[0], 1)
        self.assertEqual(run("onboarding")[1].strip(), "in progress")
        self.assertEqual(run("customize", "purple with a top hat")[0], 0)
        self.assertEqual(run("seal")[0], 0)
        self.assertEqual(run("onboarding")[1].strip(), "done")
        code, out = run("customize", "--primary", "red")
        self.assertEqual(code, 1)
        self.assertIn("reset", out)
        self.assertEqual(run("reset")[0], 1)  # needs --yes
        self.assertEqual(run("reset", "--yes")[0], 0)
        self.assertEqual(run("onboarding")[1].strip(), "not started")
        self.assertEqual(run("hatch", "pebblop", "--name", "Rocky")[0], 0)

    def test_status_tree_usage_json(self) -> None:
        self.hatch()
        status = json.loads(run("status", "--json")[1])
        self.assertEqual(status["name"], "Blaze")
        tree = json.loads(run("tree", "--json")[1])
        self.assertEqual(len(tree), 13)
        usage = json.loads(run("usage", "--json")[1])
        self.assertEqual(usage["models"]["claude-opus-5-5"]["output"], 70_000)
        self.assertEqual(run("usage", "--days", "3")[0], 0)

    def test_text_commands(self) -> None:
        self.hatch()
        for argv in (["status"], ["tree"], ["usage"], ["scan"], ["loadout"], ["statusline"],
                     ["customize", "--primary", "purple", "--add", "tophat"]):
            code, out = run(*argv)
            self.assertEqual(code, 0, argv)
            self.assertTrue(out.strip(), argv)
        self.assertIn("???", run("tree")[1])
        self.assertEqual(run("loadout", "fire_breath", "headbutt")[0], 1)  # earned, not learned yet
        self.assertEqual(run("learn", "fire_breath")[0], 1)  # look not sealed yet
        code, out = run("seal")
        self.assertIn("promptlings learn fire_breath", out)
        self.assertIn("READY", run("tree")[1])
        self.assertIn("Fire Breath", run("learn")[1])
        code, out = run("learn", "fire", "breath")
        self.assertEqual(code, 0)
        self.assertIn("learned Fire Breath", out)
        self.assertEqual(run("learn", "fire_breath")[0], 1)  # already learned
        self.assertEqual(run("loadout", "fire_breath", "headbutt")[0], 0)
        self.assertEqual(run("loadout", "inferno")[0], 1)
        self.assertEqual(run("customize", "--add", "jetpack")[0], 1)

    def test_hook_announces_new_upgrade_once(self) -> None:
        self.hatch()
        self.assertEqual(run("seal")[0], 0)
        run("status")  # the CLI's own notice must not swallow the chat one
        payload = json.loads(run("hook", "prompt-submit")[1])
        self.assertIn("UPGRADE READY", payload["systemMessage"])
        self.assertIn("Fire Breath", payload["systemMessage"])
        ctx = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("promptlings learn fire_breath", ctx)
        self.assertIn("Never learn skills on your own", ctx)
        self.assertEqual(run("hook", "prompt-submit")[1].strip(), "")  # only once
        codex = json.loads(run("hook", "prompt-submit", "--format", "codex")[1] or "{}")
        self.assertEqual(codex, {})

    def test_hook_session_start(self) -> None:
        code, out = run("hook", "session-start")
        self.assertEqual(code, 0)
        payload = json.loads(out)
        banner = payload["systemMessage"]
        self.assertIn("IS ABOUT TO HATCH", banner)
        self.assertIn("Send any message", banner)
        visible = re.sub(r"\x1b\[[0-9;]*m", "", banner)
        self.assertLessEqual(max(len(line) for line in visible.splitlines()), 48)
        self.assertIn("\x1b[", banner)  # colored by default
        self.assertIn("\\/\\/", visible)  # the cracked ASCII egg
        self.assertGreater(len(banner.splitlines()), 8)
        ctx = payload["hookSpecificOutput"]["additionalContext"]
        self.assertIn("ONBOARDING", ctx)
        self.assertIn("AskUserQuestion", ctx)
        self.assertIn("promptlings seal", ctx)
        self.assertIn("ONBOARDING", run("hook", "session-start")[1])  # offered every session
        run("onboarding", "--never")
        self.assertEqual(run("hook", "session-start")[1], "")
        run("hatch", "emberkit", "--name", "Blaze")
        self.assertIn("unfinished", run("hook", "session-start")[1])
        run("seal")
        out = json.loads(run("hook", "session-start")[1])
        self.assertIn("Blaze the Emberkit", out["systemMessage"])  # daily greeting with block sprite
        self.assertNotIn("Blaze the Emberkit", json.loads(run("hook", "session-start")[1]).get("systemMessage", ""))
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("Blaze", out["hookSpecificOutput"]["additionalContext"])
        text = run("hook", "session-start", "--format", "text")[1]
        self.assertIn("Blaze", text)
        self.assertLess(len(text), 1500)


if __name__ == "__main__":
    unittest.main()


class HookArtTest(unittest.TestCase):
    """Art drawn by hooks: the starter gallery and the post-tool creature card."""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"PROMPTLINGS_HOME": str(root / "home"),
                                                "CLAUDE_CONFIG_DIR": str(root / "claude"),
                                                "CODEX_HOME": str(root / "codex"),
                                                "PROMPTLINGS_SURFACE": "terminal"})
        self.env.start()

    def tearDown(self) -> None:
        self.env.stop()
        self.tmp.cleanup()

    def test_ide_detection(self) -> None:
        from promptlings.hooks import in_ide

        self.assertTrue(in_ide({"CLAUDE_CODE_ENTRYPOINT": "claude-vscode"}))
        self.assertTrue(in_ide({"VSCODE_PID": "42"}))  # spawned by the extension host
        # VS Code started from its own terminal passes TERM_PROGRAM on; extension-host markers still win
        self.assertTrue(in_ide({"VSCODE_PID": "1", "TERM_PROGRAM": "vscode", "ELECTRON_RUN_AS_NODE": "1"}))
        self.assertFalse(in_ide({"CLAUDE_CODE_ENTRYPOINT": "cli", "VSCODE_PID": "1"}))
        self.assertFalse(in_ide({"VSCODE_PID": "42", "TERM_PROGRAM": "vscode"}))  # integrated terminal
        self.assertFalse(in_ide({"CLAUDE_CODE_ENTRYPOINT": "cli"}))
        self.assertTrue(in_ide({"PROMPTLINGS_SURFACE": "ide"}))
        self.assertFalse(in_ide({"PROMPTLINGS_SURFACE": "terminal", "VSCODE_PID": "1"}))

    def test_ide_onboarding_goes_through_the_app(self) -> None:
        url = "http://192.168.1.5:5000/#t=tok"
        with mock.patch.dict(os.environ, {"PROMPTLINGS_SURFACE": "ide"}), \
                mock.patch("promptlings.hooks._start_app", return_value={"url": url, "kind": "lan"}):
            setup = json.loads(run("hook", "session-start")[1])["systemMessage"]
            self.assertIn(url, setup)
            self.assertIn("scan with your phone", setup)
            self.assertIn("█", setup)  # the QR code itself
        with mock.patch.dict(os.environ, {"PROMPTLINGS_SURFACE": "ide"}), \
                mock.patch("promptlings.hooks._start_app", return_value=None):
            start = json.loads(run("hook", "session-start")[1])
            self.assertNotIn("\x1b[", start["systemMessage"])
            self.assertLess(len(start["systemMessage"].splitlines()), 3)
            ctx = start["hookSpecificOutput"]["additionalContext"]
            self.assertIn("promptlings gui", ctx)
            self.assertIn("QR code", ctx)
            self.assertNotIn("AskUserQuestion", ctx)
            out = self.hook("prompt-submit", {"session_id": "s1", "prompt": "hatch!"})
            self.assertNotIn("\x1b[", out["systemMessage"])
            self.assertIn("promptlings gui", out["hookSpecificOutput"]["additionalContext"])

    def hook(self, event: str, payload: dict) -> dict:
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))):
            code, out = run("hook", event)
        self.assertEqual(code, 0)
        return json.loads(out) if out.strip() else {}

    def test_starter_gallery_once_per_session(self) -> None:
        out = self.hook("prompt-submit", {"session_id": "s1", "prompt": "hatch!"})
        art = out["systemMessage"]
        for name in ("Emberkit", "Pebblop", "Drizzlet", "Mossnap", "Sparkowl", "Gustail"):
            self.assertIn(name, art)
        self.assertIn("\x1b[38;2;", art)
        self.assertIn("FIRST action", out["hookSpecificOutput"]["additionalContext"])
        self.assertEqual(self.hook("prompt-submit", {"session_id": "s1"}), {})
        self.assertIn("systemMessage", self.hook("prompt-submit", {"session_id": "s2"}))

    def test_post_tool_card(self) -> None:
        run("hatch", "sparkowl", "--name", "Volta")
        bash = lambda c: {"tool_name": "Bash", "tool_input": {"command": c}}  # noqa: E731
        # building the look in steps draws nothing; only the final `show` does
        for step in ('"/p/bin/promptlings" customize "gold"', 'promptlings customize --paint "1,1=#ff0000"',
                     "promptlings show --format grid", "promptlings hatch", "promptlings show --species emberkit"):
            self.assertEqual(self.hook("post-tool", bash(step)), {}, step)
        out = self.hook("post-tool", bash('"/p/bin/promptlings" show'))
        self.assertIn("YOUR NEW LOOK!", out["systemMessage"])
        self.assertIn("Volta the Sparkowl", out["systemMessage"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertEqual(self.hook("post-tool", {"tool_name": "Bash", "tool_input": {"command": "ls -la"}}), {})

    def test_post_tool_app_card(self) -> None:
        gui = Path(os.environ["PROMPTLINGS_HOME"]) / "gui.json"
        gui.parent.mkdir(parents=True, exist_ok=True)
        gui.write_text(json.dumps({"url": "https://abc.lhr.life/#t=secret", "kind": "tunnel", "private": False,
                                   "note": "PUBLIC tunnel via localhost.run"}))
        out = self.hook("post-tool", {"tool_name": "Bash", "tool_input": {"command": "promptlings gui"}})
        msg = out["systemMessage"]
        self.assertIn("https://abc.lhr.life/#t=secret", msg)
        self.assertIn("Scan with your phone", msg)
        self.assertIn("PUBLIC", msg)
        self.assertEqual(self.hook("post-tool", {"tool_input": {"command": "promptlings gui --stop"}}), {})
        gui.write_text(json.dumps({"url": "http://127.0.0.1:5000/#t=x", "kind": "local", "private": True}))
        msg = self.hook("post-tool", {"tool_input": {"command": "promptlings gui"}})["systemMessage"]
        self.assertNotIn("Scan with your phone", msg)
