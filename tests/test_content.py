import unittest

from promptlings import content, elements, models


class ContentTest(unittest.TestCase):
    def test_skill_ids_unique_and_prefixed(self):
        seen = set()
        for sp in content.SPECIES.values():
            for skill in sp.skills:
                self.assertTrue(skill.id.startswith(sp.id + "."), skill.id)
                self.assertNotIn(skill.id, seen)
                seen.add(skill.id)

    def test_prereqs_exist_and_are_lower_tier(self):
        for sp in content.SPECIES.values():
            by_id = {s.id: s for s in sp.skills}
            for skill in sp.skills:
                for pre in skill.prereqs:
                    self.assertIn(pre, by_id)
                    self.assertLess(by_id[pre].tier, skill.tier)

    def test_requirements_reference_known_families_and_metrics(self):
        metrics = {"input", "output", "cache_read", "messages", "active_days"}
        for skill in content.all_skills().values():
            if skill.tier == 0:
                self.assertEqual(skill.requires, ())
                continue
            self.assertTrue(skill.requires, skill.id)
            for alternative in skill.requires:
                for family, metric, threshold in alternative:
                    self.assertIn(family, models.FAMILIES)
                    self.assertIn(metric, metrics)
                    self.assertGreater(threshold, 0)

    def test_elements_and_kinds_valid(self):
        for skill in content.all_skills().values():
            self.assertIn(skill.element, elements.ELEMENTS)
            self.assertIn(skill.kind, {"attack", "buff", "heal", "passive"})
            if skill.kind == "attack":
                self.assertGreater(skill.power, 0)

    def test_every_species_has_tree_shape(self):
        for sp in content.SPECIES.values():
            branches = [s.branch for s in sp.skills]
            for branch in ("power", "endurance", "mastery"):
                self.assertEqual(branches.count(branch), 3, (sp.id, branch))
            self.assertEqual(branches.count("capstone"), 1)
            self.assertEqual(branches.count("secret"), 1)

    def test_fire_vs_stone_is_hopeless(self):
        self.assertEqual(elements.effectiveness("ember", "stone"), 0.25)
        self.assertEqual(elements.effectiveness("tide", "ember"), elements.SUPER)
        self.assertEqual(elements.effectiveness("glitch", "stone"), 1.25)

    def test_model_families(self):
        self.assertTrue(models.in_family("claude-opus-5-5", "opus"))
        self.assertTrue(models.in_family("claude-opus-5-5", "claude"))
        self.assertFalse(models.in_family("claude-opus-5-5", "openai"))
        self.assertTrue(models.in_family("gpt-5.2-codex", "openai"))
        self.assertTrue(models.in_family("gpt-5.2-codex", "codex"))
        self.assertTrue(models.in_family("anything", "any"))


if __name__ == "__main__":
    unittest.main()
