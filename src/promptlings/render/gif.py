"""Optional animated GIF export of a battle (requires Pillow).

A simplified take on the HTML replay: both creatures with idle bob, lunges,
hit flashes, element-coloured bursts, HP bars, damage numbers,
effectiveness text and a winner frame.  Everything is drawn at a low
logical resolution and upscaled with nearest-neighbour for crisp pixels.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

from .. import sprites
from . import element_color
from .replay import snapshot_appearance

LW, LH = 200, 124  # logical canvas size
SPRITE = 2  # logical px per sprite pixel
HOME = {"a": (20, 46), "b": (116, 28)}
RGB = Tuple[int, int, int]


def _pil() -> Any:
    try:
        import PIL.Image
        import PIL.ImageDraw
        import PIL.ImageFont
    except ImportError:  # pragma: no cover - depends on the environment
        raise RuntimeError("GIF export needs Pillow: pip install Pillow") from None
    return PIL


def _rgb(color: str) -> RGB:
    return sprites.parse_hex(color)


def _mix(a: RGB, b: RGB, t: float) -> RGB:
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))  # type: ignore[return-value]


def _eff_label(m: Any) -> Optional[Tuple[str, RGB]]:
    if not isinstance(m, (int, float)) or m == 1:
        return None
    if m >= 2:
        return "SUPER EFFECTIVE!", (255, 216, 74)
    if m > 1:
        return f"GLITCHY! x{m:g}", (255, 63, 208)
    if m <= 0.25:
        return f"HOPELESS... x{m:g}", (170, 176, 196)
    return f"not very effective x{m:g}", (216, 208, 192)


class _Scene:
    def __init__(self, PIL: Any, battle: dict):
        self.PIL = PIL
        self.battle = battle
        self.snap = {s: battle.get(s) or {} for s in ("a", "b")}
        self.font = PIL.ImageFont.load_default()
        self.sprites: Dict[str, List[Any]] = {}
        self.white: Dict[str, List[Any]] = {}
        for s in ("a", "b"):
            grids = sprites.frames(snapshot_appearance(self.snap[s]), n=2)
            if s == "b":
                grids = [sprites.mirror(g) for g in grids]
            self.sprites[s] = [self._sprite_img(g) for g in grids]
            self.white[s] = [self._sprite_img(g, "#ffffff") for g in grids]
        self.maxhp = {}
        for s in ("a", "b"):
            m = int((self.snap[s].get("stats") or {}).get("hp") or 0)
            for e in battle.get("events") or []:
                hp = (e or {}).get("hp") or {}
                if isinstance(hp.get(s), (int, float)):
                    m = max(m, int(hp[s]))
            self.maxhp[s] = max(1, m)
        self.bg = self._background()

    def _sprite_img(self, grid: sprites.Grid, override: Optional[str] = None) -> Any:
        img = self.PIL.Image.new("RGBA", (32, 32), (0, 0, 0, 0))
        px = img.load()
        for y, row in enumerate(grid):
            for x, c in enumerate(row):
                if c is not None:
                    px[x, y] = _rgb(override or c) + (255,)
        return img.resize((32 * SPRITE, 32 * SPRITE), self.PIL.Image.NEAREST)

    def _background(self) -> Any:
        img = self.PIL.Image.new("RGB", (LW, LH))
        d = self.PIL.ImageDraw.Draw(img)
        ca = _rgb(element_color(self.snap["a"].get("element")))
        cb = _rgb(element_color(self.snap["b"].get("element")))
        for y in range(0, 84, 4):
            for x in range(0, LW, 8):
                base = _mix(ca, cb, x / LW)
                d.rectangle([x, y, x + 7, y + 3], fill=_mix(_mix((22, 18, 40), base, 0.5), (70, 56, 110), y / 84 * 0.5))
        ground = _mix(_mix(ca, cb, 0.5), (50, 44, 60), 0.6)
        d.rectangle([0, 84, LW, LH], fill=ground)
        for s in ("a", "b"):
            x, y = HOME[s]
            col = _rgb(element_color(self.snap[s].get("element")))
            gy = y + 32 * SPRITE - 4
            d.ellipse([x - 4, gy - 5, x + 32 * SPRITE + 4, gy + 5], fill=_mix(col, (20, 18, 34), 0.45))
        return img

    def frame(self, hp: Dict[str, float], tick: int, offsets: Optional[Dict[str, Tuple[int, int]]] = None,
              flash: Optional[str] = None, hidden: Tuple[str, ...] = (), burst: Optional[Tuple[str, str]] = None,
              texts: Tuple[Tuple[str, Tuple[int, int], RGB], ...] = (), winner: Optional[str] = None) -> Any:
        img = self.bg.copy()
        d = self.PIL.ImageDraw.Draw(img)
        offsets = offsets or {}
        for s in ("b", "a"):
            if s in hidden:
                continue
            ox, oy = offsets.get(s, (0, 0))
            x, y = HOME[s]
            src = (self.white if flash == s else self.sprites)[s]
            spr = src[tick % len(src)]
            img.paste(spr, (x + ox, y + oy), spr)
        if burst:
            side, element = burst
            col = _rgb(element_color(element))
            cx, cy = HOME[side][0] + 32, HOME[side][1] + 32
            for k in range(10):
                dx = ((k * 37 + tick * 11) % 40) - 20
                dy = ((k * 53 + tick * 7) % 36) - 18
                d.rectangle([cx + dx, cy + dy, cx + dx + 2, cy + dy + 2], fill=col if k % 3 else (255, 255, 255))
        for s, x0 in (("a", 4), ("b", LW - 96)):
            snap = self.snap[s]
            d.rectangle([x0, 3, x0 + 92, 21], fill=(33, 30, 47), outline=_rgb(element_color(snap.get("element"))))
            name = str(snap.get("name") or s.upper())[:12]
            d.text((x0 + 3, 4), name, fill=(255, 255, 255), font=self.font)
            frac = max(0.0, min(1.0, hp[s] / self.maxhp[s]))
            col = (94, 224, 122) if frac > 0.5 else (255, 216, 74) if frac > 0.2 else (255, 91, 107)
            d.rectangle([x0 + 3, 16, x0 + 89, 19], fill=(58, 53, 80))
            if frac > 0:
                d.rectangle([x0 + 3, 16, x0 + 3 + int(86 * frac), 19], fill=col)
        for txt, (tx, ty), col in texts:
            w = d.textlength(txt, font=self.font)
            d.rectangle([tx - w / 2 - 2, ty - 1, tx + w / 2 + 2, ty + 11], fill=(28, 26, 40))
            d.text((tx - w / 2, ty), txt, fill=col, font=self.font)
        if winner:
            overlay = self.PIL.Image.new("RGB", (LW, LH), (12, 10, 20))
            img = self.PIL.Image.blend(img, overlay, 0.55)
            d = self.PIL.ImageDraw.Draw(img)
            spr = self.sprites[winner][tick % 2]
            big = spr.resize((96, 96), self.PIL.Image.NEAREST)
            img.paste(big, (LW // 2 - 48, 16 - (tick % 2) * 2), big)
            for k in range(30):
                x = (k * 47 + tick * 3) % LW
                y = (k * 29 + tick * (3 + k % 3)) % LH
                d.rectangle([x, y, x + 2, y + 1], fill=[(255, 91, 107), (255, 216, 74), (94, 224, 122), (77, 168, 240)][k % 4])
            msg = f"WINNER: {str(self.snap[winner].get('name') or winner)[:18]}"
            w = d.textlength(msg, font=self.font)
            d.rectangle([LW / 2 - w / 2 - 3, 110, LW / 2 + w / 2 + 3, 122], fill=(28, 26, 40))
            d.text((LW / 2 - w / 2, 111), msg, fill=(255, 216, 74), font=self.font)
        return img


def _side(v: Any, default: str) -> str:
    return v if v in ("a", "b") else default


def write(battle: dict, path: str, scale: int = 3) -> str:
    """Write an animated GIF of ``battle`` to ``path`` and return the path."""
    PIL = _pil()
    sc = _Scene(PIL, battle)
    hp = {s: float(sc.maxhp[s]) for s in ("a", "b")}
    frames: List[Any] = []
    durations: List[int] = []
    tick = 0
    fainted: List[str] = []

    def add(img: Any, ms: int) -> None:
        nonlocal tick
        frames.append(img.resize((LW * scale, LH * scale), PIL.Image.NEAREST))
        durations.append(ms)
        tick += 1

    for e in battle.get("events") or []:
        if not isinstance(e, dict):
            continue
        new_hp = dict(hp)
        for s in ("a", "b"):
            v = (e.get("hp") or {}).get(s)
            if isinstance(v, (int, float)):
                new_hp[s] = float(v)
        hidden = tuple(fainted)
        typ = e.get("type")
        if typ == "intro":
            for k in range(4):
                off = int((3 - k) * 30)
                add(sc.frame(hp, tick, {"a": (-off, 0), "b": (off, 0)}, hidden=hidden), 90)
            add(sc.frame(hp, tick, hidden=hidden, texts=(("VS", (LW // 2, 50), (255, 216, 74)),)), 700)
        elif typ == "move":
            actor = _side(e.get("actor"), "a")
            target = _side(e.get("target"), "b" if actor == "a" else "a")
            dirx = 1 if actor == "a" else -1
            name = str(e.get("skill_name") or "")[:22]
            title = ((f"{str(sc.snap[actor].get('name') or actor)[:10]}: {name}", (LW // 2, 25), (255, 255, 255)),) if name else ()
            attack = e.get("kind") == "attack" or (not e.get("kind") and (e.get("damage") or 0) > 0)
            if attack:
                for k, off in enumerate((6, 12)):
                    add(sc.frame(hp, tick, {actor: (dirx * off, -k)}, hidden=hidden, texts=title), 90)
                if e.get("hit") is False:
                    add(sc.frame(hp, tick, {target: (-dirx * 8, -3)}, hidden=hidden,
                                 texts=title + (("MISS", (LW // 2, 60), (201, 194, 224)),)), 600)
                else:
                    el = str(e.get("element") or "neutral")
                    dmg = int(e.get("damage") or 0)
                    for k in range(3):
                        mix_hp = {s: hp[s] + (new_hp[s] - hp[s]) * (k + 1) / 3 for s in hp}
                        add(sc.frame(mix_hp, tick, {target: (-dirx * (4 - k), 0)}, flash=target if k % 2 == 0 else None,
                                     hidden=hidden, burst=(target, el),
                                     texts=title + ((f"-{dmg}", (HOME[target][0] + 32, HOME[target][1] - 4 - k * 3), (255, 255, 255)),)), 110)
                    extra = []
                    lab = _eff_label(e.get("effectiveness"))
                    if e.get("crit"):
                        extra.append(("CRITICAL HIT!", (LW // 2, 50), (255, 159, 67)))
                    if lab:
                        extra.append((lab[0], (LW // 2, 64), lab[1]))
                    add(sc.frame(new_hp, tick, hidden=hidden, texts=title + tuple(extra)), 750 if extra else 400)
            else:
                heal = int(e.get("heal") or 0)
                label = f"+{heal}" if heal else "power up!"
                for k in range(2):
                    add(sc.frame(new_hp, tick, {actor: (0, -2 * (1 - k))}, hidden=hidden, burst=(actor, str(e.get("element") or "neutral")),
                                 texts=title + ((label, (HOME[actor][0] + 32, HOME[actor][1] - 4), (125, 255, 138)),)), 300)
        elif typ == "status":
            who = _side(e.get("target"), _side(e.get("actor"), "a"))
            dmg = int(e.get("damage") or 0)
            txt = ((f"{str(e.get('status') or '').upper()} -{dmg}" if dmg else str(e.get("status") or "").upper(),
                    (HOME[who][0] + 32, HOME[who][1] - 4), (255, 138, 31)),)
            add(sc.frame(new_hp, tick, flash=who if dmg else None, hidden=hidden, texts=txt), 450)
        elif typ == "faint":
            who = _side(e.get("target"), _side(e.get("actor"), "a"))
            for k in range(3):
                add(sc.frame(new_hp, tick, {who: (0, 6 * (k + 1))}, hidden=hidden,
                             texts=(("K.O.!", (LW // 2, 56), (255, 91, 107)),)), 220)
            fainted.append(who)
        else:
            add(sc.frame(new_hp, tick, hidden=hidden), 300)
        hp = new_hp
    winner = battle.get("winner") if battle.get("winner") in ("a", "b") else ("a" if hp["a"] >= hp["b"] else "b")
    for _ in range(8):
        add(sc.frame(hp, tick, hidden=tuple(fainted), winner=winner), 160)
    if not frames:
        add(sc.frame(hp, 0), 500)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=durations, loop=0, disposal=2)
    return path
