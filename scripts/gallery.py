#!/usr/bin/env python3
"""Dev tool: write an HTML gallery of every species x cosmetic combo plus a
sample battle replay, for visual QA.

    python3 scripts/gallery.py [OUT_DIR]

OUT_DIR defaults to ``$TMPDIR/promptlings-gallery`` (never inside the repo).
Writes ``index.html`` (sprites, SVG cards, emoji renders) and ``replay.html``.
"""

from __future__ import annotations

import argparse
import html
import os
import sys
import tempfile
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from promptlings import content  # noqa: E402
from promptlings.render import emoji, replay, svg  # noqa: E402

# (label, extra appearance fields) shown for every species
COMBOS: List[tuple] = [
    ("base", {}),
    ("sleepy + tophat + scarf", {"eyes": "sleepy", "accessories": ["tophat", "scarf"]}),
    ("sparkle + wizard hat + glasses", {"eyes": "sparkle", "accessories": ["wizard_hat", "glasses"]}),
    ("fierce + sunglasses + bandana", {"eyes": "fierce", "accessories": ["sunglasses", "bandana"]}),
    ("party hat + bowtie + crown", {"accessories": ["party_hat", "bowtie"], "badges": ["champion_crown"]}),
    ("beanie + monocle + bandage", {"accessories": ["beanie", "monocle"], "badges": ["bandage"]}),
    ("bow", {"accessories": ["bow"]}),
]


def species_mutations(species_id: str) -> List[str]:
    return [s.mutation for s in content.SPECIES[species_id].skills if s.mutation]


def appearance(species_id: str, **extra: object) -> Dict[str, object]:
    sp = content.SPECIES[species_id]
    app: Dict[str, object] = {"species": species_id, "palette": dict(sp.palette), "eyes": "round",
                              "accessories": [], "mutations": [], "badges": []}
    app.update(extra)
    return app


def sample_battle() -> dict:
    """A hand-made battle that exercises every element, miss, crit, heal,
    shield, status and faint (independent of the battle engine)."""

    def snap(name: str, species: str, level: int, hp: int, trainer: str, **app: object) -> dict:
        sp = content.SPECIES[species]
        return {"trainer": trainer, "name": name, "species": species, "element": sp.element, "level": level,
                "form": 1, "stats": {"hp": hp, "atk": 90, "def": 70, "spd": 80}, "skills": [], "passives": [],
                "appearance": appearance(species, **app), "content_version": 1}

    a = snap("Blaze", "emberkit", 23, 240, "andi", mutations=["flame_mane"], accessories=["scarf"])
    b = snap("Pebs </script><b>", "pebblop", 21, 260, "sam", mutations=["rock_horns"], badges=["champion_crown"])
    hp = {"a": 240, "b": 260}
    shield = {"a": 0, "b": 0}
    events = [dict(round=0, type="intro", actor=None, target=None, skill=None, skill_name=None, element=None,
                   kind=None, hit=True, damage=0, heal=0, effectiveness=1.0, crit=False, status=None,
                   hp=dict(hp), shield=dict(shield), text="Blaze and Pebs square off! Ember vs stone.")]

    def ev(rnd: int, actor: str, name: str, element: str, kind: str = "attack", dmg: int = 0, heal: int = 0,
           eff: float = 1.0, crit: bool = False, hit: bool = True, status: object = None, gain: int = 0,
           text: str = "", typ: str = "move") -> None:
        tgt = "b" if actor == "a" else "a"
        if dmg:
            hp[tgt] = max(0, hp[tgt] - dmg)
        if heal:
            hp[actor] = min({"a": 240, "b": 260}[actor], hp[actor] + heal)
        if gain:
            shield[actor] += gain
        events.append(dict(round=rnd, type=typ, actor=actor if typ == "move" else None,
                           target=tgt if typ == "move" else actor, skill=None,
                           skill_name=name if typ == "move" else None, element=element, kind=kind,
                           hit=hit, damage=dmg, heal=heal, effectiveness=eff, crit=crit, status=status,
                           hp=dict(hp), shield=dict(shield), text=text))

    ev(1, "a", "Fire Breath", "ember", dmg=9, eff=0.25,
       text="Blaze used Fire Breath! It barely warms the granite hide… (×0.25)")
    ev(1, "b", "Rockslide", "stone", dmg=58, eff=2.0, text="Pebs used Rockslide! Super effective - it smothers the fire!")
    ev(2, "a", "Quick Pounce", "neutral", dmg=44, crit=True, text="Blaze used Quick Pounce! A critical hit!")
    ev(2, "b", "Bedrock", "stone", kind="buff", gain=60, text="Pebs anchors itself to the core of the earth. (+60 shield)")
    ev(3, "a", "Water Jet", "tide", dmg=40, eff=2.0, text="Blaze somehow used Water Jet! It erodes the rock!")
    ev(3, "b", "Tremor", "stone", hit=False, text="Pebs used Tremor… but Blaze hopped clear!")
    ev(4, "a", "Vine Snap", "bloom", dmg=52, eff=2.0, status="root", text="Vines crack the rock with roots! Pebs is rooted.")
    ev(4, "b", "Static Peck", "volt", dmg=35, text="Pebs used Static Peck! Zap. Ow.")
    ev(5, "a", "Kindle", "ember", kind="heal", heal=50, text="Blaze stokes its inner coals back to life. (+50)")
    ev(5, "b", "Gust", "gale", dmg=48, eff=2.0, text="Pebs whips up a Gust! Blaze is fanned into a firestorm!")
    ev(6, "a", "Ember Nip", "ember", dmg=30, eff=0.25, status="burn", text="Blaze used Ember Nip! Pebs is burned.")
    ev(6, "b", "", "ember", kind=None, typ="status", status="burn", dmg=15, text="Pebs is hurt by its burn! (-15)")
    ev(7, "a", "Stack Overflow", "glitch", dmg=80, eff=1.25, text="Blaze used Stack Overflow! The flames render in the wrong colours. (×1.25)")
    ev(7, "b", "Phoenix Rush", "ember", dmg=200, text="Pebs used Phoenix Rush!? Wings of fire unfurl…")
    events.append(dict(round=7, type="faint", actor=None, target="a", skill=None, skill_name=None, element=None,
                       kind=None, hit=True, damage=0, heal=0, effectiveness=1.0, crit=False, status=None,
                       hp=dict(hp), shield=dict(shield), text="Blaze fainted!"))
    events.append(dict(round=7, type="end", actor="b", target=None, skill=None, skill_name=None, element=None,
                       kind=None, hit=True, damage=0, heal=0, effectiveness=1.0, crit=False, status=None,
                       hp=dict(hp), shield=dict(shield), text="Pebs wins in 7 rounds!"))
    return {"seed": "gallery-demo", "winner": "b", "rounds": 7, "a": a, "b": b, "events": events}


def _sprite_svg(app: dict, scale: int = 5) -> str:
    from promptlings import sprites

    grid = sprites.compose(app)
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{32 * scale}" height="{32 * scale}" '
            f'viewBox="0 0 32 32" shape-rendering="crispEdges">{svg.pixel_rects(grid)}</svg>')


def build(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    parts: List[str] = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>",
        "<title>Promptlings gallery</title><style>",
        ":root{--bg:#f6f4ef;--fg:#1c1a28;--card:#fff;--line:#e2ddd2}",
        "@media (prefers-color-scheme: dark){:root{--bg:#16141f;--fg:#f2eefc;--card:#211e2f;--line:#3a3550}}",
        "body{margin:0;padding:16px;background:var(--bg);color:var(--fg);font:14px/1.4 ui-monospace,Menlo,Consolas,monospace}",
        "h2{margin:28px 0 8px}.row{display:flex;flex-wrap:wrap;gap:10px}",
        ".tile{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px;text-align:center;font-size:11px;max-width:172px}",
        ".tile svg{display:block;margin:auto;background:repeating-conic-gradient(#0001 0 25%,#0000 0 50%) 0 0/10px 10px}",
        "pre{font-size:9px;line-height:1.05}a{color:inherit}</style></head><body>",
        "<h1>Promptlings gallery</h1><p><a href='replay.html'>▶ Sample battle replay</a></p>",
    ]
    for sid, sp in content.SPECIES.items():
        parts.append(f"<h2>{html.escape(sp.name)} <small>({sp.element})</small></h2><div class='row'>")
        for label, extra in COMBOS:
            parts.append(f"<div class='tile'>{_sprite_svg(appearance(sid, **extra))}{html.escape(label)}</div>")
        for mut in content.MUTATIONS:
            own = " ★" if mut in species_mutations(sid) else ""
            parts.append(f"<div class='tile'>{_sprite_svg(appearance(sid, mutations=[mut]))}{html.escape(mut)}{own}</div>")
        maxed = appearance(sid, mutations=species_mutations(sid), accessories=["tophat"], badges=["champion_crown"])
        parts.append(f"<div class='tile'>{_sprite_svg(maxed)}all own mutations</div></div><div class='row'>")
        skills = [s for s in sp.skills if s.kind != "passive"][:4]
        info = {"name": sp.name, "level": 7 + 9 * list(content.SPECIES).index(sid), "record": {"wins": 5, "losses": 2},
                "skills": [s.id for s in skills]}
        parts.append(f"<div class='tile' style='max-width:none'>{svg.card(maxed, info)}</div>")
        parts.append(f"<div class='tile' style='max-width:none'><pre>{html.escape(emoji.render(appearance(sid)))}</pre></div>")
        parts.append(f"<div class='tile' style='max-width:none'><pre>{html.escape(emoji.render(maxed))}</pre></div></div>")
    parts.append("</body></html>")
    (out / "index.html").write_text("".join(parts), encoding="utf-8")
    (out / "replay.html").write_text(replay.html(sample_battle()), encoding="utf-8")
    return out / "index.html"


def main(argv: List[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out", nargs="?", default=os.path.join(tempfile.gettempdir(), "promptlings-gallery"))
    args = ap.parse_args(argv)
    print(build(Path(args.out)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
