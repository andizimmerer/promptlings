import json
import os
import re
import tempfile
import unittest
import xml.dom.minidom

from promptlings import content, sprites
from promptlings.render import ansi, emoji, grid, replay, svg

HEX = re.compile(r"^#[0-9a-f]{6}$")
EVIL = "</script><img onerror=alert(1)>"


def appearance(species, **extra):
    app = {"species": species, "palette": dict(content.SPECIES[species].palette), "eyes": "round",
           "accessories": [], "mutations": [], "badges": []}
    app.update(extra)
    return app


def fake_battle(name_b="Pebs"):
    """Hand-made battle per docs/CONTRACTS.md (independent of battle.py)."""

    def snap(name, species, hp):
        return {"trainer": "t-" + species, "name": name, "species": species,
                "element": content.SPECIES[species].element, "level": 12, "form": 0,
                "stats": {"hp": hp, "atk": 90, "def": 70, "spd": 80}, "skills": [], "passives": [],
                "appearance": appearance(species, accessories=["tophat"]), "content_version": 1}

    def ev(rnd, typ, actor, target, dmg, hp, **kw):
        e = {"round": rnd, "type": typ, "actor": actor, "target": target, "skill": None, "skill_name": None,
             "element": None, "kind": None, "hit": True, "damage": dmg, "heal": 0, "effectiveness": 1.0,
             "crit": False, "status": None, "hp": hp, "shield": {"a": 0, "b": 0}, "text": "..."}
        e.update(kw)
        return e

    events = [
        ev(0, "intro", None, None, 0, {"a": 200, "b": 220}, text="Go! "),
        ev(1, "move", "a", "b", 9, {"a": 200, "b": 211}, skill="emberkit.fire_breath", skill_name="Fire Breath",
           element="ember", kind="attack", effectiveness=0.25, text="Fire Breath barely warms the granite hide… (×0.25)"),
        ev(1, "move", "b", "a", 80, {"a": 120, "b": 211}, skill_name="Rockslide", element="stone", kind="attack",
           effectiveness=2.0, crit=True, text="Super effective!"),
        ev(2, "move", "a", "b", 0, {"a": 120, "b": 211}, skill_name="Water Jet", element="tide", kind="attack",
           hit=False, text="Missed!"),
        ev(2, "move", "b", "b", 0, {"a": 120, "b": 211}, skill_name="Bedrock", element="stone", kind="buff",
           shield={"a": 0, "b": 40}, text="Shielded"),
        ev(3, "move", "a", "b", 30, {"a": 120, "b": 211}, skill_name="Ember Nip", element="ember", kind="attack",
           status="burn", shield={"a": 0, "b": 10}, text="Burned"),
        ev(3, "status", None, "b", 12, {"a": 120, "b": 199}, element="ember", status="burn", shield={"a": 0, "b": 10}),
        ev(4, "move", "b", "a", 130, {"a": 0, "b": 199}, skill_name="Meteor Drop", element="stone", kind="attack"),
        ev(4, "faint", None, "a", 0, {"a": 0, "b": 199}, text="Blaze fainted!"),
        ev(4, "end", "b", None, 0, {"a": 0, "b": 199}, text=name_b + " wins!"),
    ]
    return {"seed": "unit-test-seed", "winner": "b", "rounds": 4, "a": snap("Blaze", "emberkit", 200),
            "b": snap(name_b, "pebblop", 220), "events": events}


class ComposeTest(unittest.TestCase):
    def check_grid(self, grid):
        self.assertEqual(len(grid), sprites.SIZE)
        for row in grid:
            self.assertEqual(len(row), sprites.SIZE)
            for c in row:
                self.assertTrue(c is None or HEX.match(c), c)
        self.assertIsNotNone(sprites.bbox(grid))

    def test_every_cosmetic_is_implemented(self):
        self.assertEqual(set(content.MUTATIONS), set(sprites.MUTATION_LAYERS))
        self.assertEqual(set(content.ACCESSORIES), set(sprites.ACCESSORY_FNS))
        self.assertEqual(set(content.BADGES), set(sprites.BADGE_FNS))
        self.assertEqual(set(content.EYE_STYLES), set(sprites.EYE_ART))
        self.assertEqual(set(content.SPECIES), set(sprites.SPECIES_ART))

    def test_every_species_with_every_cosmetic(self):
        variants = [{}]
        variants += [{"mutations": [m]} for m in content.MUTATIONS]
        variants += [{"accessories": [a]} for a in content.ACCESSORIES]
        variants += [{"badges": [b]} for b in content.BADGES]
        variants += [{"eyes": e} for e in content.EYE_STYLES]
        for sid in content.SPECIES:
            for extra in variants:
                with self.subTest(species=sid, extra=extra):
                    app = appearance(sid, **extra)
                    grid = sprites.compose(app)
                    self.check_grid(grid)
                    self.assertEqual(grid, sprites.compose(json.loads(json.dumps(app))))  # deterministic

    def test_cosmetics_change_the_sprite(self):
        for sid in content.SPECIES:
            base = sprites.compose(appearance(sid))
            for extra in ([{"mutations": [m]} for m in content.MUTATIONS]
                          + [{"accessories": [a]} for a in content.ACCESSORIES]
                          + [{"badges": [b]} for b in content.BADGES]
                          + [{"eyes": e} for e in content.EYE_STYLES if e != "round"]):
                with self.subTest(species=sid, extra=extra):
                    self.assertNotEqual(sprites.compose(appearance(sid, **extra)), base)

    def test_everything_at_once(self):
        for sid in content.SPECIES:
            app = appearance(sid, mutations=list(content.MUTATIONS), accessories=list(content.ACCESSORIES),
                             badges=list(content.BADGES), eyes="fierce")
            self.check_grid(sprites.compose(app))

    def test_untrusted_appearance_never_raises(self):
        for app in ({}, {"species": "nope"}, {"species": "emberkit", "palette": {"primary": "not-a-colour"}},
                    {"species": "gustail", "palette": None, "mutations": "halo", "accessories": ["jetpack"],
                     "badges": [1, None], "eyes": "laser"},
                    {"species": "drizzlet", "palette": {"primary": "purple", "eyes": "#fff"}}):
            with self.subTest(app=app):
                self.check_grid(sprites.compose(app))

    def test_palette_is_applied(self):
        app = appearance("emberkit", palette={"primary": "#123456", "secondary": "#abcdef",
                                              "accent": "#00ff00", "eyes": "#ff00ff"})
        colors = {c for row in sprites.compose(app) for c in row}
        self.assertIn("#123456", colors)
        self.assertIn("#ff00ff", colors)

    def test_frames(self):
        for n in (1, 2, 4):
            fr = sprites.frames(appearance("sparkowl"), n=n)
            self.assertEqual(len(fr), n)
            for g in fr:
                self.check_grid(g)
        two = sprites.frames(appearance("sparkowl"), n=2)
        self.assertNotEqual(two[0], two[1])

    def test_palette_helpers(self):
        self.assertEqual(sprites.parse_hex("#fff"), (255, 255, 255))
        self.assertEqual(sprites.to_hex((1, 2, 3)), "#010203")
        self.assertLess(sprites.luminance(sprites.shade("#80c0ff", 0.5)), sprites.luminance("#80c0ff"))
        self.assertGreater(sprites.luminance(sprites.lighten("#204080", 0.5)), sprites.luminance("#204080"))
        with self.assertRaises(ValueError):
            sprites.parse_hex("#12")


class PaintTest(unittest.TestCase):
    def test_paint_applies_and_erases(self):
        base = sprites.compose(appearance("emberkit"))
        painted = sprites.compose(appearance("emberkit", paint={"0,0": "#00FF00", "14,16": None, "3,3": "#abc"}))
        self.assertEqual(painted[0][0], "#00ff00")
        self.assertIsNone(painted[16][14])
        self.assertEqual(painted[3][3], "#aabbcc")
        self.assertIsNotNone(base[16][14])

    def test_paint_is_under_badges_and_over_accessories(self):
        app = appearance("emberkit", accessories=["tophat"], badges=["champion_crown"])
        base = sprites.compose(app)
        hat = [(x, y) for y in range(32) for x in range(32) if base[y][x] == sprites.FIXED["k"]]
        crown = [(x, y) for y in range(32) for x in range(32) if base[y][x] == sprites.FIXED["Y"]]
        self.assertTrue(hat and crown)
        paint = {f"{x},{y}": "#010101" for (x, y) in hat[:3] + crown[:3]}
        out = sprites.compose(dict(app, paint=paint))
        for x, y in hat[:3]:
            self.assertEqual(out[y][x], "#010101")
        for x, y in crown[:3]:
            self.assertEqual(out[y][x], sprites.FIXED["Y"])

    def test_untrusted_paint_is_ignored(self):
        base = sprites.compose(appearance("pebblop"))
        bad = {"32,0": "#ffffff", "-1,2": "#ffffff", "a,b": "#ffffff", "1,1,1": "#ffffff", "2,2": "red",
               "4,4": "#ggg000", "5,5": 7, "6,6": ["#ffffff"], 7: "#ffffff", "١,٢": "#ffffff"}
        self.assertEqual(sprites.compose(appearance("pebblop", paint=bad)), base)
        for junk in ("x", 5, ["0,0"], None):
            self.assertEqual(sprites.compose(appearance("pebblop", paint=junk)), base)

    def test_paint_cap_is_deterministic(self):
        paint = {f"{x},{y}": "#ff00ff" for y in range(32) for x in range(32)}
        parsed = sprites.parse_paint(paint)
        self.assertEqual(len(parsed), sprites.MAX_PAINT)
        self.assertEqual(set(parsed), {tuple(map(int, k.split(","))) for k in sorted(paint)[:sprites.MAX_PAINT]})

    def test_paint_follows_bob(self):
        app = appearance("gustail", paint={"17,9": "#00ff00"})
        f0, f1 = sprites.frames(app, n=2)
        self.assertEqual(f0[9][17], "#00ff00")
        self.assertEqual(f1[10][17], "#00ff00")

    def test_grid_render(self):
        app = appearance("drizzlet", paint={"0,0": "#123456"})
        out = grid.render(app)
        lines = out.splitlines()
        self.assertEqual(lines, grid.render(app).splitlines())
        rows = lines[1:33]
        self.assertTrue(all(len(r) == 2 + 64 for r in rows))
        sym = rows[0][3]
        self.assertIn(f"{sym} #123456", out)
        self.assertEqual(rows[0][5], ".")


class TextRenderTest(unittest.TestCase):
    def test_ansi(self):
        for sid in content.SPECIES:
            out = ansi.render(appearance(sid, accessories=["scarf"]))
            self.assertIn("\x1b[38;2;", out)
            self.assertIn("▀", out)
            self.assertLessEqual(len(out.splitlines()), 16)

    def test_emoji(self):
        allowed = {sq for sq, _ in emoji.SQUARES} | set(emoji.EYE_DOTS.values()) | {emoji.BLANK}
        for sid in content.SPECIES:
            out = emoji.render(appearance(sid, mutations=["halo"]))
            lines = out.splitlines()
            self.assertTrue(lines)
            for line in lines:
                self.assertLessEqual(len(line), 16)
                self.assertTrue(set(line) <= allowed, set(line) - allowed)
            self.assertEqual(len({len(line) for line in lines}), 1)  # rectangular

    def test_emoji_eyes_are_dots(self):
        out = emoji.render(appearance("emberkit"))
        self.assertTrue(set(out) & set(emoji.EYE_DOTS.values()))

    def test_emoji_gallery(self):
        items = [(f"{i} {sid}", appearance(sid)) for i, sid in enumerate(content.SPECIES, 1)]
        out = emoji.gallery(items, columns=3)
        for i, sid in enumerate(content.SPECIES, 1):
            self.assertIn(f"{i} {sid}", out)
        def columns(line):  # emoji and U+3000 are two terminal columns wide
            return sum(1 if ord(ch) < 0x2000 else 2 for ch in line)

        widths = {columns(line) for line in out.splitlines() if line}
        self.assertLessEqual(max(widths), 2 * (3 * 16 + 2))  # three creatures plus two gaps

    def test_blocks(self):
        from promptlings.render import blocks
        for sid in content.SPECIES:
            look = appearance(sid, mutations=["halo"])
            plain = blocks.lines(look, color=False)
            self.assertLessEqual(len(plain), 9)  # mascot-sized
            self.assertLessEqual(max(len(line) for line in plain), 16)
            self.assertTrue(set("".join(plain)) <= set(blocks.QUADS))
            colored = blocks.render(look)
            self.assertIn("\x1b[38;2;", colored)
            self.assertTrue(colored.count("\x1b[0m") >= 1)

    def test_emoji_nearest(self):
        self.assertEqual(emoji.nearest("#e04848"), "🟥")
        self.assertEqual(emoji.nearest("#3d7be0"), "🟦")
        self.assertEqual(emoji.nearest("#ffffff"), "⬜")
        self.assertEqual(emoji.nearest("#101010"), "⬛")


class SvgTest(unittest.TestCase):
    def test_card(self):
        for i, sid in enumerate(content.SPECIES):
            sp = content.SPECIES[sid]
            doc = svg.card(appearance(sid, mutations=["halo"]), {
                "name": EVIL, "level": 10 * i, "element": sp.element, "record": {"wins": 3, "losses": 1},
                "skills": [s.id for s in sp.skills[:3]] + [{"name": "Custom <b>", "element": "volt"}],
            })
            xml.dom.minidom.parseString(doc)  # well-formed
            self.assertNotIn("<img", doc)
            self.assertIn("crispEdges", doc)
            self.assertIn("3W", doc)

    def test_description(self):
        doc = svg.card(appearance("mossnap", description="A <b>very</b> sleepy turtle & " + "zz " * 200), {"name": "Moss"})
        xml.dom.minidom.parseString(doc)
        self.assertIn("&lt;b&gt;very", doc)
        self.assertLessEqual(len(svg.wrap_description("word " * 200)), 3)

    def test_minimal_info(self):
        xml.dom.minidom.parseString(svg.card(appearance("gustail"), {}))
        xml.dom.minidom.parseString(svg.sprite_svg(appearance("gustail")))


class ReplayTest(unittest.TestCase):
    def embedded(self, page):
        m = re.search(r'<script id="battle-data" type="application/json">(.*?)</script>', page, re.S)
        self.assertIsNotNone(m)
        return json.loads(m.group(1))

    def test_html_embeds_battle(self):
        battle = fake_battle()
        page = replay.html(battle)
        self.assertTrue(page.startswith("<!doctype html>"))
        data = self.embedded(page)
        self.assertEqual(data["battle"], battle)
        self.assertEqual(len(data["sprites"]["a"]["frames"][0]), 32)
        self.assertIn("MediaRecorder", page)
        self.assertIn("captureStream", page)
        self.assertNotIn(" ", page)
        for ext in ("http://", "https://", "src="):
            self.assertNotIn(ext, page)

    def test_malicious_names_are_escaped(self):
        page = replay.html(fake_battle(name_b=EVIL))
        self.assertNotIn(EVIL, page)
        self.assertNotIn("<img", page)
        self.assertEqual(page.count("</script>"), 2)  # data block + engine only
        self.assertEqual(self.embedded(page)["battle"]["b"]["name"], EVIL)

    def test_script_json(self):
        s = replay.script_json({"x": "</script><!-- &"})
        self.assertNotIn("<", s)
        self.assertNotIn(" ", s)
        self.assertEqual(json.loads(s)["x"], "</script><!-- &")

    def test_snapshot_without_appearance(self):
        battle = fake_battle()
        del battle["a"]["appearance"]
        battle["b"]["appearance"] = {"species": "unknown"}
        self.embedded(replay.html(battle))


try:
    import PIL  # noqa: F401
    HAVE_PIL = True
except ImportError:
    HAVE_PIL = False


@unittest.skipUnless(HAVE_PIL, "Pillow not installed")
class GifTest(unittest.TestCase):
    def test_write(self):
        from PIL import Image

        from promptlings.render import gif

        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "battle.gif")
            gif.write(fake_battle(name_b=EVIL), path, scale=1)
            with Image.open(path) as im:
                self.assertGreater(im.n_frames, 10)


if __name__ == "__main__":
    unittest.main()
