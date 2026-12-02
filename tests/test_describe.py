import os
import tempfile
import unittest
from unittest import mock

from promptlings import describe, state


class InterpretTest(unittest.TestCase):
    def test_presets_and_name(self):
        r = describe.interpret("a purple fox with a tiny top hat and sleepy eyes named Sir Puff")
        self.assertEqual(r.name, "Sir Puff")
        self.assertEqual(r.colors, {"primary": "purple"})
        self.assertEqual(r.eyes, "sleepy")
        self.assertEqual(r.accessories, ["tophat"])
        self.assertEqual(r.leftover, "")

    def test_body_parts_get_their_colors(self):
        r = describe.interpret("mint body, pink belly, gold details, red eyes")
        self.assertEqual(r.colors, {"primary": "mint", "secondary": "pink", "accent": "gold", "eyes": "red"})

    def test_unknown_details_are_left_for_painting(self):
        r = describe.interpret("black with a red lightning scar and freckles")
        self.assertIn("scar", r.leftover)
        self.assertIn("freckles", r.leftover)
        self.assertEqual(r.colors["primary"], "black")

    def test_detail_colors_stay_with_the_detail(self):
        r = describe.interpret("lavender body with a red lightning scar and a scarf")
        self.assertEqual(r.colors, {"primary": "lavender"})
        self.assertIn("red lightning scar", r.leftover)
        self.assertEqual(r.accessories, ["scarf"])

    def test_one_accessory_per_slot(self):
        r = describe.interpret("glasses and sunglasses")
        self.assertEqual(len(r.accessories), 1)


class PaintTest(unittest.TestCase):
    def test_points_ranges_and_erase(self):
        p = describe.parse_paint("1,2=#FF0000 3-4,5-6=none")
        self.assertEqual(p["1,2"], "#ff0000")
        self.assertIsNone(p["4,6"])
        self.assertEqual(len(p), 5)

    def test_rejects_bad_specs(self):
        for bad in ("1,2=red", "40,1=#ff0000", "1;2=#ff0000", "1,2=#ff00"):
            with self.assertRaises(ValueError, msg=bad):
                describe.parse_paint(bad)

    def test_paint_limit_and_storage(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"PROMPTLINGS_HOME": tmp}):
            st = state.hatch("emberkit", "Blaze", handle="andi")
            state.customize(st, description="  a   scar ", paint=describe.parse_paint("0-9,0-9=#123456"))
            look = state.appearance(st)
            self.assertEqual(look["description"], "a scar")
            self.assertEqual(len(look["paint"]), 100)
            with self.assertRaises(ValueError):
                state.customize(st, paint=describe.parse_paint("0-31,10-15=#123456"))
            state.customize(st, clear_paint=True)
            self.assertEqual(state.appearance(st)["paint"], {})


if __name__ == "__main__":
    unittest.main()
