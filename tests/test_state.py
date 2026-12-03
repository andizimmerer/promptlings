from __future__ import annotations

import json
import os
import shutil
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

from promptlings import state

TODAY = date.today().isoformat()


def ledger_with(per_model: dict, day: str = TODAY) -> dict:
    full = {m: {"input": 0, "output": 0, "cache_read": 0, "messages": 0, **v}
            for m, v in per_model.items()}
    return {"days": {day: full}}


EMPTY: dict = {"days": {}}


def learn_all(st: dict, ledger: dict) -> list[str]:
    """Learn every earned skill, chains included (what a user picking everything would get)."""
    learned = []
    while True:
        ready = state.ready_skills(st, ledger)
        if not ready:
            return learned
        for skill in ready:
            state.learn(st, ledger, skill.id)
            learned.append(skill.id)


class StateTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        patcher = mock.patch.dict(os.environ, {"PROMPTLINGS_HOME": str(self.tmp), "USER": "tester"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.st = state.hatch("emberkit", "Blaze")


class HatchAndCustomizeTest(StateTestCase):
    def test_hatch_persists_with_starters(self) -> None:
        st = state.load()
        self.assertEqual((st["name"], st["handle"]), ("Blaze", "tester"))
        self.assertEqual(st["unlocked"], ["emberkit.headbutt", "emberkit.ember_nip"])
        self.assertEqual(state.window_start(st), date.today() - timedelta(days=14))
        with self.assertRaises(ValueError):
            state.hatch("dragon", "X")

    def test_customize(self) -> None:
        state.customize(self.st, primary="purple", accent="#abc", add=["tophat", "scarf"], eyes="sparkle")
        state.customize(self.st, add=["beanie"], remove=["scarf"])
        look = state.appearance(state.load())
        self.assertEqual(look["palette"]["primary"], "#8e5cd9")
        self.assertEqual(look["palette"]["accent"], "#aabbcc")
        self.assertEqual(look["accessories"], ["beanie"])
        self.assertEqual(look["eyes"], "sparkle")
        for bad in ({"primary": "notacolor"}, {"add": ["jetpack"]}, {"eyes": "laser"}, {"name": ""}):
            with self.assertRaises(ValueError):
                state.customize(self.st, **bad)
        state.customize(self.st, reset=True)
        look = state.appearance(self.st)
        self.assertEqual(look["accessories"], [])
        self.assertEqual(look["palette"]["primary"], "#e8622c")


class UnlockTest(StateTestCase):
    def test_no_usage_only_starters(self) -> None:
        self.assertEqual(state.refresh_unlocks(self.st, EMPTY), [])
        self.assertEqual(len(state.unlocked_skills(self.st)), 2)

    def test_earned_skills_wait_for_the_user(self) -> None:
        ledger = ledger_with({"claude-opus-5-5": {"output": 300_000}})
        self.assertEqual(state.refresh_unlocks(self.st, ledger), ["emberkit.fire_breath"])
        self.assertEqual(state.refresh_unlocks(self.st, ledger), [])  # announced once
        self.assertEqual(len(state.load()["unlocked"]), 2)  # nothing learned automatically
        self.assertEqual(state.appearance(self.st)["mutations"], [])
        fb = next(p for p in state.progress(self.st, ledger) if p["id"] == "emberkit.fire_breath")
        self.assertTrue(fb["ready"])
        self.assertNotEqual((state.next_unlock(self.st, ledger) or {}).get("id"), "emberkit.fire_breath")

    def test_learning_opens_the_next_tier(self) -> None:
        ledger = ledger_with({"claude-opus-5-5": {"output": 300_000}})
        with self.assertRaisesRegex(ValueError, "needs Fire Breath first"):
            state.learn(self.st, ledger, "flame mane")
        self.assertEqual(state.learn(self.st, ledger, "Fire Breath").id, "emberkit.fire_breath")
        self.assertEqual(state.refresh_unlocks(self.st, ledger), ["emberkit.flame_mane"])
        state.learn(self.st, ledger, "flame_mane")
        self.assertIn("emberkit.flame_mane", state.load()["unlocked"])
        self.assertEqual(state.appearance(self.st)["mutations"], ["flame_mane"])
        with self.assertRaisesRegex(ValueError, "already learned"):
            state.learn(self.st, ledger, "fire_breath")

    def test_cannot_learn_unearned(self) -> None:
        with self.assertRaisesRegex(ValueError, "isn't earned yet"):
            state.learn(self.st, EMPTY, "fire_breath")
        with self.assertRaisesRegex(ValueError, "no skill called"):
            state.learn(self.st, EMPTY, "moonbeam")

    def test_learned_skill_fills_free_loadout_slot(self) -> None:
        ledger = ledger_with({"claude-opus-5-5": {"output": 300_000}})
        state.set_loadout(self.st, ["headbutt"])
        state.learn(self.st, ledger, "fire_breath")
        self.assertEqual(self.st["loadout"], ["emberkit.headbutt", "emberkit.fire_breath"])

    def test_codex_alternative_and_secret(self) -> None:
        ledger = ledger_with({"gpt-5.5-codex": {"output": 60_000}, "claude-haiku-5-5": {"output": 100_000}})
        new = state.refresh_unlocks(self.st, ledger)
        self.assertIn("emberkit.fire_breath", new)
        self.assertIn("emberkit.stack_overflow", new)

    def test_usage_before_nest_egg_ignored(self) -> None:
        old = (date.today() - timedelta(days=30)).isoformat()
        ledger = ledger_with({"claude-opus-5-5": {"output": 10_000_000}}, day=old)
        self.assertEqual(state.refresh_unlocks(self.st, ledger), [])
        self.assertEqual(state.level(self.st, ledger), 1)

    def test_progress_reports_best_alternative(self) -> None:
        ledger = ledger_with({"claude-opus-5-5": {"output": 10_000}, "gpt-5": {"output": 25_000}})
        fb = next(p for p in state.progress(self.st, ledger) if p["id"] == "emberkit.fire_breath")
        self.assertFalse(fb["unlocked"])
        self.assertTrue(fb["prereqs_met"])
        self.assertEqual(fb["pct"], 50)
        self.assertEqual(fb["best"], [{"family": "openai", "metric": "output", "have": 25_000,
                                       "need": 50_000, "pct": 50}])


class LevelAndLoadoutTest(StateTestCase):
    def test_level_and_stats_formula(self) -> None:
        ledger = ledger_with({"claude-opus-5-5": {"output": 100_000, "input": 5_000_000}})
        xp = 100_000 + 5_000_000 // 50
        lvl = min(50, 1 + int((xp / 5000) ** 0.4))
        self.assertEqual(state.level(self.st, ledger), lvl)
        self.st["form"] = 2
        s = state.stats(self.st, ledger)
        mult = (1 + 0.04 * (lvl - 1)) * 1.04
        self.assertEqual(s["atk"], round(85 * mult))
        self.assertEqual(s["hp"], round(70 * mult * 2.5))
        self.assertGreaterEqual(state.level_for_xp(state.xp_for_level(lvl + 1)), lvl + 1)

    def test_default_loadout_includes_support(self) -> None:
        ledger = ledger_with({"claude-opus-5-5": {"output": 300_000},
                              "claude-sonnet-5-5": {"input": 6_000_000}})
        learn_all(self.st, ledger)
        ids = state.default_loadout(self.st)
        self.assertEqual(len(ids), 4)
        kinds = {state.species_of(self.st).skill(i).kind for i in ids}
        self.assertTrue(kinds - {"attack"})

    def test_set_loadout_validation(self) -> None:
        state.set_loadout(self.st, ["headbutt"])
        self.assertEqual([s.id for s in state.loadout(state.load())], ["emberkit.headbutt"])
        with self.assertRaises(ValueError):
            state.set_loadout(self.st, ["inferno"])
        with self.assertRaises(ValueError):
            state.set_loadout(self.st, ["headbutt"] * 2)
        with self.assertRaises(ValueError):
            state.set_loadout(self.st, ["a", "b", "c", "d", "e"])
        state.set_loadout(self.st, [])
        self.assertIsNone(self.st["loadout"])

    def test_snapshot_shape(self) -> None:
        snap = state.snapshot(self.st, EMPTY)
        self.assertEqual(set(snap), {"trainer", "name", "species", "element", "level", "form",
                                     "stats", "skills", "passives", "appearance", "content_version"})
        self.assertEqual(snap["level"], 1)
        self.assertTrue(all(s["kind"] != "passive" for s in snap["skills"]))
        json.dumps(snap)


class BattleResultTest(StateTestCase):
    def test_idempotent_record_and_badges(self) -> None:
        self.assertTrue(state.apply_battle_result(self.st, "b1", False))
        self.assertFalse(state.apply_battle_result(self.st, "b1", False))
        self.assertEqual(self.st["form"], -1)
        self.assertIn("bandage", self.st["badges"])
        for i in range(3):
            state.apply_battle_result(self.st, f"w{i}", True)
        st = state.load()
        self.assertEqual(st["record"], {"wins": 3, "losses": 1, "streak": 3})
        self.assertEqual(st["badges"], ["champion_crown"])
        state.apply_battle_result(st, "l2", False)
        self.assertEqual(st["badges"], ["bandage"])

    def test_form_clamped(self) -> None:
        for i in range(15):
            state.apply_battle_result(self.st, f"w{i}", True)
        self.assertEqual(self.st["form"], 10)
        for i in range(20):
            state.apply_battle_result(self.st, f"l{i}", False)
        self.assertEqual(self.st["form"], -5)


class PublicCardTest(StateTestCase):
    def test_card_is_fuzzy(self) -> None:
        ledger = ledger_with({"claude-opus-5-5": {"output": 300_000}})
        learn_all(self.st, ledger)
        exact = sum(state.stats(self.st, ledger).values())
        card = state.public_card(self.st, ledger)
        self.assertNotIn("stats", card)
        self.assertNotIn("skills", card)
        self.assertNotIn("level", card)
        self.assertNotIn("fire_breath", json.dumps(card))
        self.assertEqual(card["skill_count"], 4)
        self.assertEqual(card["power_rumor"] % 10, 0)
        self.assertTrue(exact * 0.8 - 10 <= card["power_rumor"] <= exact * 1.2 + 10)
        lvl = state.level(self.st, ledger)
        lo, hi = map(int, card["level_band"].split("-"))
        self.assertTrue(lo <= lvl <= hi)
        # Stable within a day, so coworkers can't average repeated syncs away.
        rumors = {state.public_card(self.st, ledger)["power_rumor"] for _ in range(5)}
        self.assertEqual(len(rumors), 1)
        other = dict(self.st, rumor_secret="another-secret")
        self.assertNotIn("rumor_secret", state.public_card(other, ledger))


if __name__ == "__main__":
    unittest.main()
