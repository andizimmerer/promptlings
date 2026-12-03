from __future__ import annotations

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from promptlings import painter, sprites

REAL_FIND = painter.find_cli


def fake_run(reply: str, code: int = 0, seen: list | None = None):
    def run(cmd, **kw):
        if seen is not None:
            seen.append((cmd, kw))
        return subprocess.CompletedProcess(cmd, code, stdout=reply, stderr="boom" if code else "")
    return run


class PainterTest(unittest.TestCase):
    look = sprites.default_appearance("drizzlet")

    def setUp(self):
        patcher = mock.patch("promptlings.painter.find_cli", side_effect=lambda n: f"/bin/{n}")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_parse_reply_ignores_chatter_and_caps(self):
        text = "Sure!\n```\n19,10=#FF0000 18,11=#ff0000 40,1=#ffffff 0-31,0-31=#00ff00\n```"
        paint = painter.parse_reply(text, limit=10)
        self.assertEqual(paint["19,10"], "#ff0000")
        self.assertNotIn("40,1", paint)
        self.assertEqual(len(paint), 10)
        self.assertEqual(painter.parse_reply("I can't do that"), {})

    def test_backend_choice(self):
        with mock.patch("promptlings.painter.find_cli", side_effect=lambda n: "/bin/codex" if n == "codex" else None):
            self.assertEqual(painter.backend({}), "codex")
            self.assertIsNone(painter.backend({"PROMPTLINGS_PAINTER": "claude"}))
            self.assertIsNone(painter.backend({"PROMPTLINGS_PAINTER": "off"}))
        self.assertEqual(painter.backend({}), "claude")

    def test_finds_codex_inside_the_vscode_extension(self):
        with tempfile.TemporaryDirectory() as home:
            exe = Path(home, ".vscode/extensions/openai.chatgpt-26.5.1-darwin-arm64/bin/macos-aarch64/codex")
            exe.parent.mkdir(parents=True)
            exe.write_text("#!/bin/sh\n")
            exe.chmod(0o755)
            with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}), \
                    mock.patch("shutil.which", return_value=None):
                self.assertEqual(REAL_FIND("codex"), str(exe))

    def test_codex_retries_without_reasoning_override(self):
        cmds = []

        def run(cmd, **kw):
            cmds.append(cmd)
            if "model_reasoning_effort=\"low\"" in cmd:
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="error: unknown variant `low`")
            Path(cmd[cmd.index("--output-last-message") + 1]).write_text("5,5=#abcdef")
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        self.assertEqual(painter.paint(self.look, "a dot", "codex", run=run), {"5,5": "#abcdef"})
        self.assertEqual(len(cmds), 2)
        self.assertEqual(cmds[0][0], "/bin/codex")
        self.assertIn("--ephemeral", cmds[0])

    def test_codex_error_is_reported(self):
        run = fake_run("", code=2)
        with self.assertRaisesRegex(painter.PaintError, r"codex failed \(exit 2\): boom"):
            painter.paint(self.look, "x", "codex", run=run)

    def test_claude_runs_without_tools_or_hooks(self):
        seen: list = []
        paint = painter.paint(self.look, "a red scar", "claude", run=fake_run("19,10=#ff0000", seen=seen))
        self.assertEqual(paint, {"19,10": "#ff0000"})
        cmd, kw = seen[0]
        self.assertEqual(cmd[:2], ["/bin/claude", "-p"])
        self.assertEqual(cmd[cmd.index("--tools") + 1], "")
        self.assertIn("disableAllHooks", cmd[cmd.index("--settings") + 1])
        self.assertIn("--strict-mcp-config", cmd)
        self.assertEqual(kw["env"]["PROMPTLINGS_INTERNAL"], "1")
        self.assertIn("a red scar", kw["input"])
        self.assertIn(" 0 1 2 3", kw["input"])  # the grid

    def test_codex_reads_last_message_file(self):
        def run(cmd, **kw):
            out = cmd[cmd.index("--output-last-message") + 1]
            with open(out, "w") as f:
                f.write("3,4=#00ff00")
            return subprocess.CompletedProcess(cmd, 0, stdout="log noise 1,1=#ffffff", stderr="")
        self.assertEqual(painter.paint(self.look, "a dot", "codex", run=run), {"3,4": "#00ff00"})

    def test_errors(self):
        with self.assertRaisesRegex(painter.PaintError, "didn't return any pixels"):
            painter.paint(self.look, "x", "claude", run=fake_run("no"))
        with self.assertRaisesRegex(painter.PaintError, "failed"):
            painter.paint(self.look, "x", "claude", run=fake_run("", code=1))

        def slow(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 1)
        with self.assertRaisesRegex(painter.PaintError, "too long"):
            painter.paint(self.look, "x", "claude", run=slow)


if __name__ == "__main__":
    unittest.main()
