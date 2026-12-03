import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from promptlings import cli, interactive, state


class InteractiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.root = root
        self.env = mock.patch.dict(os.environ, {"PROMPTLINGS_HOME": str(root / "home"),
                                                "CLAUDE_CONFIG_DIR": str(root / "claude"),
                                                "CODEX_HOME": str(root / "codex")})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_cli(self, argv, answers=(), tty=True):
        out = io.StringIO()
        with mock.patch.object(interactive, "is_interactive", return_value=tty), \
                mock.patch("builtins.input", side_effect=list(answers)), redirect_stdout(out):
            code = cli.main(argv)
        return code, out.getvalue()

    def test_bare_command_runs_the_wizard(self):
        code, out = self.run_cli([], ["5", "", "gold body with a scarf", "y"])
        self.assertEqual(code, 0)
        st = state.load()
        self.assertEqual((st["species"], st["name"]), ("sparkowl", "Volta"))  # first name idea
        self.assertTrue(state.is_sealed(st))
        self.assertIn("scarf", st["accessories"])
        self.assertIn("LOCKED IN!", out)

    def test_wizard_can_change_before_locking(self):
        self.run_cli([], ["gust", "Breezy", "", "c", "purple", "y"])
        st = state.load()
        self.assertEqual(st["name"], "Breezy")
        self.assertEqual(st["colors"]["primary"], "#8e5cd9")

    def test_bailing_out_keeps_an_unsealed_creature(self):
        self.run_cli([], ["1", "Blaze", EOFError()])
        self.assertFalse(state.is_sealed(state.load()))
        code, out = self.run_cli([], ["", "Y"])  # resumes at the look step
        self.assertEqual(code, 0)
        self.assertTrue(state.is_sealed(state.load()))

    def test_home_screen_without_terminal_never_prompts(self):
        code, out = self.run_cli([], [], tty=False)
        self.assertEqual(code, 0)
        self.assertIn("No Promptling yet", out)
        state.seal(state.hatch("mossnap", "Sprout"))
        code, out = self.run_cli([], [], tty=False)
        self.assertIn("Sprout the Mossnap", out)
        self.assertIn("promptlings tree", out)

    def test_reset_asks_in_a_terminal(self):
        state.seal(state.hatch("mossnap", "Sprout"))
        self.assertEqual(self.run_cli(["reset"], ["n"])[0], 1)
        self.assertIsNotNone(state.load())
        self.assertEqual(self.run_cli(["reset"], ["y"])[0], 0)
        self.assertIsNone(state.load())

    def test_shortcuts_parse(self):
        parser = cli.build_parser()
        self.assertEqual(parser.parse_args(["fight", "mira"]).handle, "mira")
        self.assertTrue(callable(parser.parse_args(["inbox"]).func))
        self.assertTrue(callable(parser.parse_args(["sync"]).func))

    def test_link_symlinks_a_checkout(self):
        bin_dir = self.root / "bin"
        with redirect_stdout(io.StringIO()):
            self.assertEqual(interactive.link_cli(bin_dir), 0)
            self.assertEqual(interactive.link_cli(bin_dir), 0)  # idempotent
        target = bin_dir / "promptlings"
        self.assertTrue(target.is_symlink())
        self.assertTrue(target.resolve().name == "promptlings")

    def test_link_refuses_to_clobber(self):
        bin_dir = self.root / "bin"
        bin_dir.mkdir()
        (bin_dir / "promptlings").write_text("someone else's script")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(interactive.link_cli(bin_dir), 1)


if __name__ == "__main__":
    unittest.main()
