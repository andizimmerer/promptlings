from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from promptlings import arena, battle, cli_arena, state
from promptlings.arena import Arena, ArenaError, Config, DirTransport, GitTransport

from test_battle import make_snap

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def card(handle: str, species: str) -> dict:
    return {"trainer": handle, "name": species.title(), "species": species, "element": "?",
            "level_band": "15-19", "record": {"wins": 0, "losses": 0}, "power_rumor": 500,
            "appearance": {"mutations": ["spiky_tail"]}}


class Users:
    """Two (or more) users sharing one arena, each with their own PROMPTLINGS_HOME."""

    def __init__(self, tmp: Path):
        self.tmp = tmp
        self.clock = T0

    def now(self) -> datetime:
        return self.clock

    @contextlib.contextmanager
    def as_user(self, handle: str):
        home = self.tmp / f"home-{handle}"
        home.mkdir(exist_ok=True)
        with mock.patch.dict(os.environ, {"PROMPTLINGS_HOME": str(home)}):
            yield


class ArenaFlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.shared = self.tmp / "shared"
        self.shared.mkdir()
        self.users = Users(self.tmp)
        self.snaps = {"andi": make_snap("emberkit", 20, trainer="andi"),
                      "mira": make_snap("pebblop", 20, trainer="mira")}

    def arena_for(self, handle: str) -> Arena:
        return Arena(DirTransport(self.shared), handle, now=self.users.now)

    def sync(self, handle: str) -> list[arena.Challenge]:
        with self.users.as_user(handle):
            return self.arena_for(handle).sync(card(handle, self.snaps[handle]["species"]))

    def start(self, message: str = "fight me") -> str:
        self.sync("mira")
        with self.users.as_user("andi"):
            ch = self.arena_for("andi").challenge("mira", message, self.snaps["andi"], card("andi", "emberkit"))
        return ch.id

    def accept(self, cid: str) -> None:
        with self.users.as_user("mira"):
            self.arena_for("mira").accept(cid, self.snaps["mira"])

    def test_full_flow(self):
        cid = self.start()
        challenge = json.loads((self.shared / "challenges" / f"{cid}.json").read_text())
        self.assertNotIn("snapshot", challenge)
        self.assertEqual(challenge["challenger_card"]["species"], "emberkit")
        with self.users.as_user("mira"):
            summary = arena.pending_summary()  # no config yet
            self.assertIsNone(summary)
            Config("dir", str(self.shared), "mira").save()
            summary = arena.pending_summary()
        self.assertIn("1 new challenge from andi (Emberkit 'Emberkit')", summary)

        self.accept(cid)
        self.assertEqual(self.arena_for("andi").get(cid).status, "awaiting_reveal")
        with self.users.as_user("andi"):
            Config("dir", str(self.shared), "andi").save()
            self.assertIn("mira accepted", arena.pending_summary())
        done = self.sync("andi")  # auto-reveal + resolve
        self.assertEqual([c.id for c in done], [cid])
        rec = done[0].record
        self.assertEqual(rec["result"], "fought")
        self.assertIn(rec["winner"], ("andi", "mira"))
        self.assertEqual(rec["battle"]["a"]["trainer"], "andi")

        # anyone can re-verify: same seed from both salts, same battle
        reveal = json.loads((self.shared / "reveals" / f"{cid}.json").read_text())
        resp = json.loads((self.shared / "responses" / f"{cid}.json").read_text())
        seed = arena.battle_seed(cid, reveal["salt"], resp["salt"])
        self.assertEqual(battle.simulate(reveal["snapshot"], resp["snapshot"], seed), rec["battle"])

        before = (self.shared / "battles" / f"{cid}.json").read_bytes()
        self.assertEqual([c.id for c in self.sync("mira")], [cid])
        self.assertEqual(self.sync("mira"), [])  # reported once per machine
        self.assertEqual((self.shared / "battles" / f"{cid}.json").read_bytes(), before)
        with self.users.as_user("andi"):
            self.assertTrue((Path(os.environ["PROMPTLINGS_HOME"]) / "secrets" / f"{cid}.json").exists())

    def test_tampered_reveal_is_void(self):
        cid = self.start()
        self.accept(cid)
        with self.users.as_user("andi"):
            secret_file = arena.Arena.secret_path(cid)
            secret = json.loads(secret_file.read_text())
            secret["snapshot"]["level"] = 50  # swap in a stronger creature after committing
            secret_file.write_text(json.dumps(secret))
        rec = self.sync("andi")[0].record
        self.assertEqual(rec["result"], "void")
        self.assertIn("Cheater!", rec["note"])
        self.assertIsNone(rec["winner"])

    def test_invalid_defender_snapshot_is_void(self):
        cid = self.start()
        self.snaps["mira"] = dict(self.snaps["mira"], stats={"hp": 9999, "atk": 999, "def": 999, "spd": 999})
        self.accept(cid)
        rec = self.sync("andi")[0].record
        self.assertEqual(rec["result"], "void")
        self.assertIn("mira", rec["note"])

    def test_decline(self):
        cid = self.start()
        with self.users.as_user("mira"):
            self.arena_for("mira").decline(cid)
            with self.assertRaises(ArenaError):
                self.arena_for("mira").accept(cid, self.snaps["mira"])
        self.assertEqual(self.arena_for("andi").get(cid).status, "declined")
        self.assertEqual(self.sync("andi"), [])
        with self.users.as_user("andi"):  # a new challenge is allowed after a decline
            self.arena_for("andi").challenge("mira", "", self.snaps["andi"], card("andi", "emberkit"))
            with self.assertRaises(ArenaError):
                self.arena_for("andi").challenge("mira", "", self.snaps["andi"], card("andi", "emberkit"))

    def test_rules(self):
        self.sync("mira")
        with self.users.as_user("andi"):
            ar = self.arena_for("andi")
            for target in ("andi", "nobody", "Bad Handle!"):
                with self.assertRaises(ArenaError):
                    ar.challenge(target, "", self.snaps["andi"], card("andi", "emberkit"))
        cid = self.start()
        with self.users.as_user("andi"), self.assertRaises(ArenaError):
            self.arena_for("andi").accept(cid, self.snaps["andi"])  # not addressed to andi

    def test_expiry(self):
        cid = self.start()
        self.users.clock = T0 + timedelta(days=8)
        self.assertEqual(self.arena_for("mira").get(cid).status, "expired")
        with self.users.as_user("mira"), self.assertRaises(ArenaError):
            self.arena_for("mira").accept(cid, self.snaps["mira"])

    def test_forfeit_when_challenger_never_reveals(self):
        cid = self.start()
        self.accept(cid)
        with self.users.as_user("andi"):
            arena.Arena.secret_path(cid).unlink()  # e.g. challenged from another machine
        self.assertEqual(self.sync("andi"), [])
        self.users.clock = T0 + timedelta(days=4)
        rec = self.sync("mira")[0].record
        self.assertEqual((rec["result"], rec["winner"]), ("forfeit", "mira"))

    def test_foreign_response_ignored(self):
        cid = self.start()
        with self.users.as_user("eve"):
            arena._write_json(self.shared / "responses" / f"{cid}.json",
                              {"id": cid, "from": "eve", "accepted": False})
        self.assertEqual(self.arena_for("andi").get(cid).status, "pending")


class CliTest(unittest.TestCase):
    """The CLI layer with state functions stubbed (no real creature needed)."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.shared = self.tmp / "shared"
        self.users = Users(self.tmp)
        self.applied: dict[str, list] = {}

    def run_cli(self, handle: str, species: str, *argv: str) -> str:
        import argparse
        parser = argparse.ArgumentParser()
        cli_arena.register(parser.add_subparsers())
        args = parser.parse_args(argv)
        args.ledger = {}
        st = {"handle": handle}
        snap = make_snap(species, 15, trainer="whoever")
        patches = [
            mock.patch.object(state, "load", return_value=st),
            mock.patch.object(state, "snapshot", return_value=snap),
            mock.patch.object(state, "public_card", return_value=card(handle, species)),
            mock.patch.object(state, "apply_battle_result",
                              side_effect=lambda s, bid, won: self.applied.setdefault(handle, []).append((bid, won))),
        ]
        out = io.StringIO()
        with self.users.as_user(handle), contextlib.ExitStack() as stack, contextlib.redirect_stdout(out):
            for p in patches:
                stack.enter_context(p)
            self.assertEqual(args.func(args), 0, out.getvalue())
        return out.getvalue()

    def test_cli_round_trip(self):
        self.run_cli("mira", "mossnap", "arena", "setup", "--dir", str(self.shared), "--handle", "mira")
        self.run_cli("andi", "drizzlet", "arena", "setup", "--dir", str(self.shared), "--handle", "andi")
        self.run_cli("mira", "mossnap", "arena", "sync")
        self.assertIn("mira", self.run_cli("andi", "drizzlet", "arena", "list"))
        self.assertIn("spiky tail", self.run_cli("andi", "drizzlet", "arena", "scout", "mira"))
        self.run_cli("andi", "drizzlet", "challenge", "mira", "-m", "hi\x1b[31m there")
        inbox = self.run_cli("mira", "mossnap", "arena", "inbox")
        self.assertIn("hi[31m there", inbox)
        self.assertNotIn("\x1b", inbox)
        cid = next(p.stem for p in (self.shared / "challenges").glob("*.json"))
        self.run_cli("mira", "mossnap", "accept", cid)
        self.assertIn(cid, self.run_cli("andi", "drizzlet", "arena", "sync"))
        self.run_cli("mira", "mossnap", "arena", "sync")
        self.assertEqual(len(self.applied["andi"]), 1)
        self.assertNotEqual(self.applied["andi"][0][1], self.applied["mira"][0][1])
        self.assertIn("fought", self.run_cli("mira", "mossnap", "arena", "history"))
        replay = self.run_cli("mira", "mossnap", "replay", cid)
        self.assertTrue("Replay:" in replay or "play-by-play" in replay)

    def test_wild(self):
        out = self.run_cli("andi", "gustail", "wild", "--level", "7")
        self.assertIn("Practice only", out)
        self.assertNotIn("andi", self.applied)
        home = self.tmp / "home-andi"
        fid = next(p.stem for p in (home / "battles").glob("wild-*.json"))
        self.run_cli("andi", "gustail", "replay", fid)


@unittest.skipUnless(shutil.which("git"), "git not installed")
class GitTransportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.remote = self.tmp / "team.git"
        subprocess.run(["git", "init", "--quiet", "--bare", str(self.remote)], check=True)
        env = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "t@example.com",
               "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "t@example.com",
               "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
        patcher = mock.patch.dict(os.environ, env)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.users = Users(self.tmp)

    def arena_for(self, handle: str) -> Arena:
        return Arena(GitTransport(str(self.remote), self.tmp / f"clone-{handle}"), handle, now=self.users.now)

    def test_git_flow(self):
        andi, mira = self.arena_for("andi"), self.arena_for("mira")
        with self.users.as_user("mira"):
            mira.sync(card("mira", "pebblop"))
        with self.users.as_user("andi"):
            andi.sync(card("andi", "drizzlet"))  # clones the repo, picks up mira's card
            self.assertIn("mira", andi.trainers())
            andi.transport.pull()
            cid = andi.challenge("mira", "", make_snap("drizzlet", trainer="andi"), card("andi", "drizzlet")).id
            andi.transport.push("challenge")
        with self.users.as_user("mira"):
            mira.transport.pull()
            mira.accept(cid, make_snap("pebblop", trainer="mira"))
            mira.transport.push("accept")
        with self.users.as_user("andi"):
            rec = andi.sync(card("andi", "drizzlet"))[0].record
        self.assertEqual(rec["result"], "fought")
        with self.users.as_user("mira"):
            self.assertEqual(mira.sync(card("mira", "pebblop"))[0].record, rec)

    def test_concurrent_pushes_rebase(self):
        andi, mira = self.arena_for("andi"), self.arena_for("mira")
        andi.transport.pull()
        mira.transport.pull()  # both cloned the empty repo
        andi.publish_card(card("andi", "drizzlet"))
        mira.publish_card(card("mira", "pebblop"))
        andi.transport.push("andi")
        mira.transport.push("mira")  # rejected first, then rebased onto andi's commit
        andi.transport.pull()
        self.assertEqual(set(andi.trainers()), {"andi", "mira"})


if __name__ == "__main__":
    unittest.main()
