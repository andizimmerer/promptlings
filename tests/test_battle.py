from __future__ import annotations

import unittest

from promptlings import battle, content

EVENT_KEYS = {"round", "type", "actor", "target", "skill", "skill_name", "element", "kind", "hit",
              "damage", "heal", "effectiveness", "crit", "status", "hp", "shield", "text"}


def make_snap(species: str, level: int = 20, skills: list[str] | None = None,
              passives: list[str] | None = None, element: str | None = None, trainer: str = "t") -> dict:
    sp = content.SPECIES[species]
    if skills is None:
        skills = [s.id for s in sp.skills if s.tier == 0]
    return {
        "trainer": trainer, "name": sp.name, "species": species, "element": element or sp.element,
        "level": level, "form": 0, "stats": battle.stats_for(species, level),
        "skills": [sp.skill(i).battle_dict() for i in skills],
        "passives": [sp.skill(i).battle_dict() for i in (passives or [])],
        "appearance": {"species": species}, "content_version": content.CONTENT_VERSION,
    }


class SimulateTest(unittest.TestCase):
    def test_deterministic(self):
        a, b = make_snap("emberkit"), make_snap("drizzlet")
        self.assertEqual(battle.simulate(a, b, "seed-1"), battle.simulate(a, b, "seed-1"))
        texts = {tuple(e["text"] for e in battle.simulate(a, b, f"s{i}")["events"]) for i in range(5)}
        self.assertGreater(len(texts), 1)

    def test_schema(self):
        r = battle.simulate(make_snap("emberkit"), make_snap("mossnap"), "x")
        self.assertEqual(set(r), {"seed", "winner", "rounds", "a", "b", "events"})
        self.assertIn(r["winner"], ("a", "b"))
        self.assertEqual(r["events"][0]["type"], "intro")
        self.assertEqual(r["events"][-1]["type"], "end")
        self.assertEqual(r["events"][-1]["actor"], r["winner"])
        for ev in r["events"]:
            self.assertEqual(set(ev), EVENT_KEYS)
            self.assertTrue(ev["text"])
            self.assertGreaterEqual(min(ev["hp"].values()), 0)

    def test_type_disadvantage(self):
        ember_only = ["emberkit.ember_nip", "emberkit.fire_breath"]

        def win_rate(defender_element: str) -> float:
            wins = 0
            for i in range(60):
                a = make_snap("emberkit", skills=ember_only)
                b = make_snap("pebblop", skills=["pebblop.headbutt"], element=defender_element)
                wins += battle.simulate(a, b, f"t{i}")["winner"] == "a"
            return wins / 60

        self.assertLess(win_rate("stone"), win_rate("neutral") - 0.4)

    def test_ai_avoids_resisted_moves_and_commentary_roasts(self):
        a = make_snap("emberkit", skills=["emberkit.ember_nip", "emberkit.quick_pounce"])
        moves = [e for i in range(20) for e in battle.simulate(a, make_snap("pebblop"), f"r{i}")["events"]
                 if e["type"] == "move" and e["actor"] == "a"]
        fire = sum(e["skill"] == "emberkit.ember_nip" for e in moves)
        self.assertLess(fire, len(moves) / 3)
        only_fire = make_snap("emberkit", skills=["emberkit.fire_breath"])
        text = " ".join(e["text"] for e in battle.simulate(only_fire, make_snap("pebblop"), "z")["events"])
        self.assertIn("granite hide", text)
        self.assertIn("×0.25", text)

    def test_every_effect_runs(self):
        seen: set[str] = set()
        for sp in content.SPECIES.values():
            actives = [s.id for s in sp.skills if s.kind != "passive"]
            passives = [s.id for s in sp.skills if s.kind == "passive"]
            for chunk in range(0, len(actives), 4):
                for foe in content.SPECIES:
                    for i in range(3):
                        a = make_snap(sp.id, 30, actives[chunk:chunk + 4], passives)
                        b = make_snap(foe, 30, None, [s.id for s in content.SPECIES[foe].skills if s.kind == "passive"])
                        r = battle.simulate(a, b, f"{sp.id}{chunk}{foe}{i}")
                        for ev in r["events"]:
                            for st in (ev["status"] or "").split(","):
                                seen.add(st)
        for status in ("burn", "soak", "root", "stun", "stat", "heal", "shield", "dodge", "crit",
                       "recoil", "thorns", "regen", "faint", "winner", "stat_end"):
            self.assertIn(status, seen)

    def test_priority_and_first_strike(self):
        slow = make_snap("pebblop", skills=["pebblop.headbutt"])
        racer = make_snap("sparkowl", skills=["sparkowl.race_condition"])
        racer["stats"]["spd"] = 1
        for i in range(5):
            first = next(e for e in battle.simulate(slow, racer, f"p{i}")["events"] if e["type"] == "move")
            self.assertEqual(first["actor"], "b")
        opener = make_snap("gustail", skills=["gustail.headbutt"], passives=["gustail.slipstream"])
        opener["stats"]["spd"] = 1
        first = next(e for e in battle.simulate(slow, opener, "o")["events"] if e["type"] == "move")
        self.assertEqual(first["actor"], "b")

    def test_round_cap(self):
        a = make_snap("mossnap", 50, ["mossnap.photosynthesis", "mossnap.leaf_cape", "mossnap.headbutt"],
                      ["mossnap.deep_roots"])
        b = make_snap("drizzlet", 50, ["drizzlet.bubble_shield", "drizzlet.mist_veil", "drizzlet.splash"],
                      ["drizzlet.regenerate"])
        r = battle.simulate(a, b, "stall")
        self.assertEqual(r["rounds"], battle.MAX_ROUNDS)
        self.assertIn("Time!", r["events"][-1]["text"])

    def test_sturdy(self):
        tank = make_snap("pebblop", 5, ["pebblop.headbutt"], ["pebblop.sturdy"])
        hitter = make_snap("drizzlet", 50, ["drizzlet.leviathan_call"])
        texts = " ".join(e["text"] for i in range(5) for e in battle.simulate(hitter, tank, f"s{i}")["events"])
        self.assertIn("Sturdy", texts)


class HelpersTest(unittest.TestCase):
    def test_wild_opponent(self):
        for lvl in (1, 5, 12, 30, 50):
            w = battle.wild_opponent(lvl, f"w{lvl}")
            self.assertEqual(battle.validate_snapshot(w), [])
            self.assertTrue(w["name"].startswith("Wild "))
            self.assertEqual(w["level"], lvl)
        self.assertEqual(battle.wild_opponent(10, "same"), battle.wild_opponent(10, "same"))
        low = battle.wild_opponent(1, "x")
        self.assertTrue(all(content.all_skills()[s["id"]].tier == 0 for s in low["skills"]))

    def test_digest(self):
        snap = make_snap("gustail")
        d = battle.snapshot_digest(snap, "salt")
        self.assertEqual(d, battle.snapshot_digest(dict(reversed(list(snap.items()))), "salt"))
        self.assertNotEqual(d, battle.snapshot_digest(snap, "salt2"))
        self.assertNotEqual(d, battle.snapshot_digest(dict(snap, level=21), "salt"))

    def test_validate_rejects_tampering(self):
        snap = make_snap("emberkit")
        self.assertEqual(battle.validate_snapshot(snap), [])
        buffed = dict(snap, stats=dict(snap["stats"], atk=999))
        self.assertTrue(battle.validate_snapshot(buffed))
        forged = make_snap("emberkit")
        forged["skills"][0]["power"] = 250
        self.assertTrue(battle.validate_snapshot(forged))
        stolen = make_snap("emberkit")
        stolen["skills"].append(content.SPECIES["pebblop"].skill("pebblop.rockslide").battle_dict())
        self.assertTrue(battle.validate_snapshot(stolen))
        self.assertTrue(battle.validate_snapshot("nope"))


if __name__ == "__main__":
    unittest.main()
