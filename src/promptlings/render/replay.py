"""Self-contained HTML battle replay (the "fight video").

``html(battle)`` returns one HTML file with no external assets: the battle
JSON and pre-composed sprite frames are embedded (XSS-safe), and a small
canvas engine plays the event log back with element particle effects, HP and
shield bars, damage numbers, effectiveness banners, a commentary ticker and a
winner screen.  A "Download video" button records a full playthrough with
``canvas.captureStream()`` + ``MediaRecorder`` into a ``.webm`` file.

Append ``#t=<ms>`` to the URL to open paused at a given time (handy for
screenshots and sharing a moment).
"""

from __future__ import annotations

import html as _html
import json
from typing import Dict, List

from .. import elements, sprites
from . import ELEMENT_COLORS

# Characters used to encode palette indices in sprite rows ('.' = transparent).
ALPHABET = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ!#$%()*+,-/:;=?@[]^_{|}~"


def script_json(data: object) -> str:
    """JSON that is safe to embed inside a ``<script>`` element.

    Escapes ``<``, ``>`` and ``&`` (so ``</script>`` and ``<!--`` can never
    appear) plus U+2028/U+2029, which are line terminators in older JS.
    """
    text = json.dumps(data, ensure_ascii=False, separators=(",", ":"), default=str)
    return (
        text.replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace(" ", "\\u2028")
        .replace(" ", "\\u2029")
    )


def snapshot_appearance(snapshot: dict) -> dict:
    """The appearance dict of a battle snapshot (species default if missing)."""
    app = snapshot.get("appearance") if isinstance(snapshot, dict) else None
    if isinstance(app, dict) and app.get("species"):
        return app
    species = (snapshot or {}).get("species", "emberkit") if isinstance(snapshot, dict) else "emberkit"
    try:
        return sprites.default_appearance(str(species))
    except KeyError:
        return sprites.default_appearance("emberkit")


def sprite_payload(appearance: dict, mirror: bool = False, n: int = 4) -> dict:
    """Idle frames as palette-indexed strings: ``{palette, alphabet, frames}``."""
    grids = sprites.frames(appearance, n=n)
    if mirror:
        grids = [sprites.mirror(g) for g in grids]
    palette: List[str] = []
    index: Dict[str, str] = {}

    def code(color: str) -> str:
        if color not in index:
            if len(palette) < len(ALPHABET):
                index[color] = ALPHABET[len(palette)]
                palette.append(color)
            else:  # absurdly colourful sprite: reuse the nearest colour
                rgb = sprites.parse_hex(color)
                best = min(palette, key=lambda c: sum((a - b) ** 2 for a, b in zip(sprites.parse_hex(c), rgb)))
                index[color] = index[best]
        return index[color]

    frames = [["".join("." if c is None else code(c) for c in row) for row in g] for g in grids]
    return {"palette": palette, "alphabet": ALPHABET[: len(palette)], "frames": frames}


def payload(battle: dict) -> dict:
    a = battle.get("a") or {}
    b = battle.get("b") or {}
    return {
        "battle": battle,
        "sprites": {"a": sprite_payload(snapshot_appearance(a)), "b": sprite_payload(snapshot_appearance(b), mirror=True)},
        "elements": ELEMENT_COLORS,
        "emoji": elements.ELEMENT_EMOJI,
    }


def html(battle: dict) -> str:
    """Render a battle (``battle.simulate`` output) as a standalone HTML page."""
    a = battle.get("a") or {}
    b = battle.get("b") or {}
    title = f"{a.get('name', 'Challenger')} vs {b.get('name', 'Defender')} - Promptlings battle"
    return _TEMPLATE.replace("__TITLE__", _html.escape(title)).replace("__DATA__", script_json(payload(battle)))


_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
:root{--bg:#14121d;--panel:#211e2f;--line:#3a3550;--fg:#f2eefc;--muted:#a9a3c0;--accent:#ffd84a}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--fg)}
body{font:14px/1.4 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;display:flex;flex-direction:column;align-items:center;min-height:100vh;padding:16px}
h1{font-size:16px;margin:2px 0 12px;font-weight:700;text-align:center;overflow-wrap:anywhere}
.stage{width:min(960px,100%);aspect-ratio:640/420;background:#000;border:3px solid var(--line);border-radius:8px;overflow:hidden}
canvas{width:100%;height:100%;display:block;image-rendering:pixelated;image-rendering:crisp-edges}
.bar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-top:10px;width:min(960px,100%)}
button{font:inherit;background:var(--panel);color:var(--fg);border:2px solid var(--line);border-radius:6px;padding:6px 12px;cursor:pointer}
button:hover:not(:disabled){border-color:var(--accent)}
button:disabled{opacity:.5;cursor:not-allowed}
.progress{flex:1;min-width:120px;height:10px;background:#2a2638;border-radius:5px;cursor:pointer;position:relative;overflow:hidden}
.progress>div{position:absolute;left:0;top:0;bottom:0;width:0;background:var(--accent)}
.note{color:var(--muted);font-size:12px;margin-top:8px;min-height:1.4em;text-align:center}
</style>
</head>
<body>
<h1 id="title">Promptlings battle</h1>
<div class="stage"><canvas id="stage" width="1280" height="840" aria-label="Battle replay"></canvas></div>
<div class="bar">
  <button id="play" type="button">⏸ Pause</button>
  <button id="restart" type="button">⟲ Restart</button>
  <button id="speed" type="button">Speed 1×</button>
  <div class="progress" id="progress" title="Seek"><div id="fill"></div></div>
  <button id="video" type="button">⬇ Download video</button>
</div>
<div class="note" id="note"></div>
<script id="battle-data" type="application/json">__DATA__</script>
<script>
(function () {
'use strict';
var DATA = JSON.parse(document.getElementById('battle-data').textContent);
var B = DATA.battle || {};
var EVENTS = Array.isArray(B.events) ? B.events : [];
var ELC = DATA.elements || {};
var W = 640, H = 420, RES = 2, PX = 5, SZ = 32 * PX, IMPACT = 1000;
var cv = document.getElementById('stage');
var ctx = cv.getContext('2d');
var SNAP = { a: B.a || {}, b: B.b || {} };
var SIDES = ['a', 'b'];
var FONT = 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';

function nameOf(s) { return String(SNAP[s].name || (s === 'a' ? 'Challenger' : 'Defender')); }
function short(str, n) { str = String(str); return str.length > n ? str.slice(0, n - 1) + '…' : str; }
function other(s) { return s === 'a' ? 'b' : 'a'; }
function num(v, d) { return (typeof v === 'number' && isFinite(v)) ? v : d; }
function elOf(s) { return String(SNAP[s].element || 'neutral'); }
function elColor(e) { return ELC[e] || ELC.neutral || '#b4b4c0'; }
document.getElementById('title').textContent = nameOf('a') + '  vs  ' + nameOf('b');

// ---------------------------------------------------------------- utils
function hr(i, k) { var x = Math.sin(i * 127.1 + k * 311.7 + 0.5) * 43758.5453; return x - Math.floor(x); }
function clamp(v, a, b) { return Math.max(a, Math.min(b, v)); }
function lerp(a, b, t) { return a + (b - a) * t; }
function ease(t) { t = clamp(t, 0, 1); return t * t * (3 - 2 * t); }
function win(lt, a, b) { return clamp((lt - a) / (b - a), 0, 1); }
function live(lt, a, b) { return lt >= a && lt < b; }
function hexRgb(h) { var n = parseInt(String(h).slice(1), 16) || 0; return [(n >> 16) & 255, (n >> 8) & 255, n & 255]; }
function rgb(c) { return 'rgb(' + (c[0] | 0) + ',' + (c[1] | 0) + ',' + (c[2] | 0) + ')'; }
function mixc(a, b, t) { return [lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t)]; }
function px(x, y, s, color) { ctx.fillStyle = color; s = Math.max(1, Math.round(s)); ctx.fillRect(Math.round(x - s / 2), Math.round(y - s / 2), s, s); }
function text(str, x, y, o) {
  o = o || {};
  ctx.font = (o.weight || 'bold') + ' ' + (o.size || 14) + 'px ' + FONT;
  ctx.textAlign = o.align || 'left';
  ctx.textBaseline = o.baseline || 'alphabetic';
  if (o.outline !== null) {
    ctx.lineJoin = 'round'; ctx.lineWidth = o.lw || 4; ctx.strokeStyle = o.outline || '#1c1a28';
    ctx.strokeText(str, x, y);
  }
  ctx.fillStyle = o.color || '#ffffff';
  ctx.fillText(str, x, y);
}
function box(x, y, w, h, fill, border) {
  ctx.fillStyle = border || '#1c1a28'; ctx.fillRect(x, y, w, h);
  ctx.fillStyle = fill; ctx.fillRect(x + 2, y + 2, w - 4, h - 4);
}

// ---------------------------------------------------------------- sprites
function makeSprite(sp) {
  var out = { normal: [], white: [], red: [], cyan: [], gray: [] };
  var pal = sp.palette || [], alpha = sp.alphabet || '';
  (sp.frames || []).forEach(function (rows) {
    function mk(fn) {
      var c = document.createElement('canvas'); c.width = 32; c.height = 32;
      var g = c.getContext('2d');
      rows.forEach(function (row, y) {
        for (var x = 0; x < row.length; x++) {
          var ch = row[x]; if (ch === '.') continue;
          var col = pal[alpha.indexOf(ch)]; if (!col) continue;
          g.fillStyle = fn(col); g.fillRect(x, y, 1, 1);
        }
      });
      return c;
    }
    out.normal.push(mk(function (c) { return c; }));
    out.white.push(mk(function () { return '#ffffff'; }));
    out.red.push(mk(function (c) { var v = hexRgb(c); return rgb([255, v[1] * 0.2, v[2] * 0.4]); }));
    out.cyan.push(mk(function (c) { var v = hexRgb(c); return rgb([0, 200 + v[1] * 0.2, 255]); }));
    out.gray.push(mk(function (c) { var v = hexRgb(c), l = 0.3 * v[0] + 0.59 * v[1] + 0.11 * v[2]; return rgb([l, l, l * 1.1]); }));
  });
  if (!out.normal.length) { var e = document.createElement('canvas'); e.width = e.height = 32; ['normal', 'white', 'red', 'cyan', 'gray'].forEach(function (k) { out[k].push(e); }); }
  return out;
}
var SPR = { a: makeSprite(DATA.sprites.a), b: makeSprite(DATA.sprites.b) };

// ---------------------------------------------------------------- timeline
var MAXHP = {};
SIDES.forEach(function (s) {
  var m = num((SNAP[s].stats || {}).hp, 0);
  EVENTS.forEach(function (e) { if (e && e.hp && num(e.hp[s], 0) > m) m = e.hp[s]; });
  MAXHP[s] = Math.max(1, m);
});
function isAttack(e) { return e.kind === 'attack' || (!e.kind && num(e.damage, 0) > 0); }
function durOf(e) {
  switch (e.type) {
    case 'intro': return 2400;
    case 'move': return isAttack(e) ? (e.hit === false ? 1800 : 2200) : 1800;
    case 'status': return 1400;
    case 'faint': return 1900;
    case 'end': return 900;
    default: return 1200;
  }
}
// Lasting conditions shown as chips.  Only confirmed by `status` events
// (move events may list a skill's possible effects, not the applied ones).
var STATUS_TURNS = { stun: 0, burn: 1, soak: 1, root: 1 };
function statusList(e) { return String(e.status || '').split(',').filter(function (k) { return k; }); }
var STEPS = [], tAcc = 0;
var hpRun = { a: MAXHP.a, b: MAXHP.b }, shRun = { a: 0, b: 0 }, FAINT = { a: Infinity, b: Infinity };
var statusRun = { a: {}, b: {} };
EVENTS.forEach(function (e, i) {
  if (!e || typeof e !== 'object') return;
  var hpA = { a: num(e.hp && e.hp.a, hpRun.a), b: num(e.hp && e.hp.b, hpRun.b) };
  var shA = { a: num(e.shield && e.shield.a, shRun.a), b: num(e.shield && e.shield.b, shRun.b) };
  var round = num(e.round, 0);
  if (e.type === 'status') {
    var who = (e.target === 'a' || e.target === 'b') ? e.target : e.actor;
    statusList(e).forEach(function (k) {
      if ((who === 'a' || who === 'b') && k in STATUS_TURNS) statusRun[who][k] = round + STATUS_TURNS[k];
    });
  }
  var active = { a: [], b: [] };
  SIDES.forEach(function (s) { Object.keys(statusRun[s]).forEach(function (k) { if (statusRun[s][k] >= round) active[s].push(k); }); });
  var d = durOf(e);
  STEPS.push({ e: e, i: STEPS.length, start: tAcc, dur: d, hp0: { a: hpRun.a, b: hpRun.b }, hp1: hpA, sh0: { a: shRun.a, b: shRun.b }, sh1: shA, status: active });
  if (e.type === 'faint') { var f = (e.target === 'a' || e.target === 'b') ? e.target : e.actor; if (f === 'a' || f === 'b') FAINT[f] = Math.min(FAINT[f], STEPS.length - 1); }
  hpRun = hpA; shRun = shA; tAcc += d;
});
var BATTLE_END = tAcc, TOTAL = tAcc + 5200;
var WINNER = (B.winner === 'a' || B.winner === 'b') ? B.winner : (hpRun.a >= hpRun.b ? 'a' : 'b');
function locate(t) {
  var st = null;
  for (var k = 0; k < STEPS.length; k++) { if (t >= STEPS[k].start) st = STEPS[k]; else break; }
  return st;
}

// ---------------------------------------------------------------- layout
var HOME = { a: { x: 92, y: 178 }, b: { x: 388, y: 128 } };
var GROUND = { a: 338, b: 288 };
function center(s) { return { x: HOME[s].x + SZ / 2, y: HOME[s].y + SZ / 2 + 12 }; }
function dirOf(s) { return s === 'a' ? 1 : -1; }

// ---------------------------------------------------------------- background
var BG = (function () {
  var c = document.createElement('canvas'); c.width = W; c.height = H;
  var g = c.getContext('2d');
  var ca = hexRgb(elColor(elOf('a'))), cb = hexRgb(elColor(elOf('b')));
  var night = [22, 18, 40], dusk = [70, 56, 110];
  var B8 = [0, 32, 8, 40, 2, 34, 10, 42, 48, 16, 56, 24, 50, 18, 58, 26, 12, 44, 4, 36, 14, 46, 6, 38, 60, 28, 52, 20, 62, 30, 54, 22];
  for (var y = 0; y < 250; y += 4) {
    for (var x = 0; x < W; x += 4) {
      var tx = x / W, ty = y / 250;
      var base = mixc(ca, cb, ease(tx));
      var col = mixc(mixc(night, base, 0.55), dusk, ty * 0.45);
      var d = B8[((y / 4) % 4) * 8 + ((x / 4) % 8)] / 64;
      var k = Math.floor(ty * 8 + d) / 8;
      col = mixc(col, mixc(base, [255, 255, 255], 0.2), k * 0.35);
      g.fillStyle = rgb(col); g.fillRect(x, y, 4, 4);
    }
  }
  for (var i = 0; i < 40; i++) { g.fillStyle = 'rgba(255,255,255,' + (0.25 + hr(i, 9) * 0.5) + ')'; g.fillRect(Math.floor(hr(i, 1) * W), Math.floor(hr(i, 2) * 130), 2, 2); }
  // hills (two parallax layers)
  [[180, 0.35, 0.020, 30], [215, 0.5, 0.034, 18]].forEach(function (L, li) {
    var hc = mixc(mixc(ca, cb, 0.5), [20, 18, 34], 0.55 + li * 0.15);
    g.fillStyle = rgb(hc);
    for (var x2 = 0; x2 < W; x2 += 4) {
      var h = L[0] + Math.sin(x2 * L[2] + li * 2) * L[3] + Math.sin(x2 * L[2] * 2.7) * L[3] * 0.4;
      g.fillRect(x2, Math.round(h / 4) * 4, 4, 260 - h);
    }
  });
  // ground
  var gtop = 250;
  for (var y3 = gtop; y3 < H; y3 += 4) {
    var f = (y3 - gtop) / (H - gtop);
    var gcol = mixc(mixc(mixc(ca, cb, 0.5), [60, 52, 70], 0.6), [24, 20, 34], f * 0.6);
    for (var x3 = 0; x3 < W; x3 += 4) {
      var stripe = ((x3 + y3 * 2) % 64) < 4 ? 0.08 : 0;
      g.fillStyle = rgb(mixc(gcol, [255, 255, 255], stripe)); g.fillRect(x3, y3, 4, 4);
    }
  }
  // platforms
  SIDES.forEach(function (s) {
    var cx = HOME[s].x + SZ / 2, cy = GROUND[s], col = hexRgb(elColor(elOf(s)));
    g.fillStyle = rgb(mixc(col, [20, 18, 34], 0.55));
    g.beginPath(); g.ellipse(cx, cy, 96, 20, 0, 0, Math.PI * 2); g.fill();
    g.fillStyle = rgb(mixc(col, [40, 36, 60], 0.25));
    g.beginPath(); g.ellipse(cx, cy - 3, 90, 16, 0, 0, Math.PI * 2); g.fill();
    g.fillStyle = rgb(mixc(col, [255, 255, 255], 0.25));
    g.beginPath(); g.ellipse(cx, cy - 5, 80, 11, 0, 0, Math.PI * 2); g.fill();
  });
  return c;
})();

// ---------------------------------------------------------------- particles / fx
var FIRE = ['#fff6b0', '#ffd84a', '#ff8a1f', '#e2471d'];
var WATER = ['#e8f6ff', '#9fd6ff', '#4da8f0', '#2c6fc2'];
var LEAF = ['#b6f078', '#68cc58', '#2f8a3a'];
var ROCK = ['#c9bfae', '#a08f74', '#6e604c'];
var VOLT = ['#ffffff', '#fff6a8', '#ffd84a'];
var WIND = ['#ffffff', '#dff7f3', '#8fd8cf'];
var GLITCH = ['#ff3fd0', '#2ef2ff', '#7dff8a', '#ffffff'];

function star(x, y, r, color) {
  ctx.fillStyle = color; r = Math.max(1, Math.round(r));
  ctx.fillRect(Math.round(x - r), Math.round(y - 1), r * 2, 3);
  ctx.fillRect(Math.round(x - 1), Math.round(y - r), 3, r * 2);
  ctx.fillRect(Math.round(x - r / 3), Math.round(y - r / 3), Math.round(r / 1.5), Math.round(r / 1.5));
}
function diamond(x, y, r, color, rot) {
  ctx.save(); ctx.translate(Math.round(x), Math.round(y)); ctx.rotate(rot || 0);
  ctx.fillStyle = color; ctx.fillRect(-r, -r / 2, r * 2, r); ctx.fillRect(-r / 2, -r, r, r * 2);
  ctx.restore();
}
function bubble(c, r, alpha) {
  ctx.save(); ctx.globalAlpha = alpha;
  ctx.fillStyle = 'rgba(166,244,255,0.18)'; ctx.beginPath(); ctx.arc(c.x, c.y, r, 0, Math.PI * 2); ctx.fill();
  ctx.lineWidth = 4; ctx.strokeStyle = '#a6f4ff'; ctx.stroke();
  ctx.lineWidth = 2; ctx.strokeStyle = '#3fb4e0'; ctx.beginPath(); ctx.arc(c.x, c.y, r + 3, 0, Math.PI * 2); ctx.stroke();
  ctx.fillStyle = '#ffffff'; ctx.fillRect(Math.round(c.x - r * 0.55), Math.round(c.y - r * 0.6), 8, 4); ctx.fillRect(Math.round(c.x - r * 0.68), Math.round(c.y - r * 0.42), 4, 6);
  ctx.restore();
}

var FX = {
  ember: function (S, T, lt) {
    var tr = win(lt, 420, IMPACT);
    if (live(lt, 420, IMPACT + 80)) for (var k = 0; k < 18; k++) {
      var d = tr * 1.4 - k * 0.04; if (d < 0 || d > 1) continue;
      var p = ease(d);
      px(lerp(S.x, T.x, p) + (hr(k, 1) - 0.5) * 18, lerp(S.y, T.y, p) - Math.sin(Math.PI * p) * 46 + (hr(k, 2) - 0.5) * 18, 6 + (1 - k / 18) * 10, FIRE[(k + (lt / 70 | 0)) % 4]);
    }
    var ip = win(lt, IMPACT, IMPACT + 850);
    if (ip > 0 && ip < 1) {
      for (var j = 0; j < 12; j++) { var h = (1 - ip) * (40 + 50 * hr(j, 6)); for (var q = 0; q < h; q += 8) px(T.x - 50 + j * 9, T.y + 56 - q, 9 - q / 12, FIRE[Math.min(3, (q / 16 | 0))]); }
      for (var m = 0; m < 28; m++) {
        var a = hr(m, 3) * Math.PI * 2, r = ip * (30 + hr(m, 4) * 60);
        px(T.x + Math.cos(a) * r, T.y + Math.sin(a) * r * 0.6 - ip * 50 * hr(m, 5), Math.max(2, 9 * (1 - ip)), FIRE[(m + (ip * 8 | 0)) % 4]);
      }
    }
  },
  tide: function (S, T, lt) {
    var tr = ease(win(lt, 420, IMPACT));
    if (live(lt, 420, IMPACT + 180)) {
      var fade = 1 - win(lt, IMPACT, IMPACT + 180);
      var hx = lerp(S.x, T.x, tr), hy = lerp(S.y, T.y, tr), len = Math.hypot(hx - S.x, hy - S.y);
      ctx.save(); ctx.globalAlpha = fade;
      for (var s = 0; s < len; s += 5) {
        var f = s / Math.max(1, len), x = lerp(S.x, hx, f), y = lerp(S.y, hy, f) + Math.sin(s * 0.15 + lt * 0.03) * 4;
        px(x, y, 14 - 4 * f, WATER[2]); px(x, y - 2, 7, WATER[1]);
        if (((s / 5) | 0) % 5 === 0) px(x, y - 4, 3, WATER[0]);
      }
      ctx.restore();
    }
    var ip = win(lt, IMPACT, IMPACT + 900);
    if (ip > 0 && ip < 1) {
      ctx.save(); ctx.globalAlpha = 1 - ip; ctx.strokeStyle = WATER[1]; ctx.lineWidth = 4;
      ctx.beginPath(); ctx.ellipse(T.x, T.y + 60, 20 + ip * 90, 6 + ip * 18, 0, 0, Math.PI * 2); ctx.stroke(); ctx.restore();
      for (var k = 0; k < 26; k++) {
        var vx = (hr(k, 1) - 0.5) * 220, vy = -(120 + hr(k, 2) * 160), tt = ip * 0.9;
        px(T.x + vx * tt, T.y + vy * tt + 320 * tt * tt, 4 + 6 * (1 - ip), WATER[k % 3]);
      }
    }
  },
  bloom: function (S, T, lt) {
    var tr = win(lt, 420, IMPACT);
    if (live(lt, 420, IMPACT + 60)) for (var k = 0; k < 10; k++) {
      var d = tr * 1.3 - k * 0.03; if (d < 0 || d > 1) continue;
      var p = ease(d), ang = p * Math.PI * 2 + k;
      diamond(lerp(S.x, T.x, p) + Math.cos(ang) * 16, lerp(S.y, T.y, p) + Math.sin(ang) * 16 - Math.sin(Math.PI * p) * 30, 6, LEAF[k % 3], lt * 0.01 + k);
    }
    var ip = win(lt, IMPACT - 100, IMPACT + 900);
    if (ip > 0 && ip < 1) {
      var grow = ease(ip * 2.2), fade = 1 - win(ip, 0.7, 1);
      ctx.save(); ctx.globalAlpha = fade;
      for (var v = 0; v < 5; v++) {
        var bx = T.x - 60 + v * 30, h = grow * (70 + hr(v, 4) * 50);
        for (var y = 0; y < h; y += 4) { var wob = Math.sin(y * 0.12 + v) * 8; px(bx + wob, T.y + 70 - y, 6, LEAF[2]); px(bx + wob - 1, T.y + 70 - y, 3, LEAF[1]); }
        diamond(bx + Math.sin(h * 0.12 + v) * 8, T.y + 70 - h, 6, LEAF[0], v);
      }
      ctx.restore();
    }
  },
  stone: function (S, T, lt) {
    for (var k = 0; k < 7; k++) {
      var t0 = 380 + k * 70, p = win(lt, t0, t0 + 420); if (p <= 0) continue;
      var x = T.x - 66 + hr(k, 1) * 132, sz = 14 + hr(k, 2) * 14;
      var y = lerp(-40, T.y + 10 + hr(k, 3) * 40, p * p);
      if (p >= 1) { var bp = win(lt, t0 + 420, t0 + 900); if (bp >= 1) continue; y += -Math.sin(Math.PI * bp) * 20; x += (hr(k, 4) - 0.5) * 60 * bp; ctx.globalAlpha = 1 - bp; }
      ctx.fillStyle = '#1c1a28'; ctx.fillRect(Math.round(x - sz / 2) - 2, Math.round(y - sz / 2) - 2, Math.round(sz) + 4, Math.round(sz) + 4);
      ctx.fillStyle = ROCK[1]; ctx.fillRect(Math.round(x - sz / 2), Math.round(y - sz / 2), Math.round(sz), Math.round(sz));
      ctx.fillStyle = ROCK[0]; ctx.fillRect(Math.round(x - sz / 2), Math.round(y - sz / 2), Math.round(sz / 2), 4);
      ctx.fillStyle = ROCK[2]; ctx.fillRect(Math.round(x - sz / 2), Math.round(y + sz / 2) - 4, Math.round(sz), 4);
      ctx.globalAlpha = 1;
    }
    var ip = win(lt, IMPACT, IMPACT + 800);
    if (ip > 0 && ip < 1) for (var m = 0; m < 10; m++) {
      ctx.globalAlpha = (1 - ip) * 0.8;
      var r = 6 + ip * (14 + hr(m, 5) * 12);
      ctx.fillStyle = ROCK[0]; ctx.beginPath(); ctx.arc(T.x - 80 + m * 18, T.y + 66 - ip * 16 * hr(m, 6), r, 0, Math.PI * 2); ctx.fill();
      ctx.globalAlpha = 1;
    }
  },
  volt: function (S, T, lt) {
    if (live(lt, 380, IMPACT)) for (var k = 0; k < 8; k++) { var a = lt * 0.02 + k * 0.8; px(S.x + Math.cos(a) * 50, S.y + Math.sin(a) * 50, 5, VOLT[k % 3]); }
    if (live(lt, IMPACT - 160, IMPACT + 360)) {
      var flick = (lt / 55) | 0;
      for (var b = 0; b < 2; b++) {
        var pts = [], x = T.x + (hr(flick, b) - 0.5) * 40;
        for (var y = -10; y < T.y + 10; y += 22) { pts.push([x, y]); x += (hr(flick + y, b + 3) - 0.5) * 46; }
        pts.push([T.x, T.y]);
        [[12, 'rgba(255,216,74,0.55)'], [6, VOLT[2]], [2, VOLT[0]]].forEach(function (L) {
          ctx.lineWidth = L[0]; ctx.strokeStyle = L[1]; ctx.lineJoin = 'miter'; ctx.beginPath();
          pts.forEach(function (p, i) { if (i) ctx.lineTo(p[0], p[1]); else ctx.moveTo(p[0], p[1]); }); ctx.stroke();
        });
      }
    }
    var ip = win(lt, IMPACT, IMPACT + 700);
    if (ip > 0 && ip < 1) for (var m = 0; m < 20; m++) {
      var ang = hr(m, 7) * Math.PI * 2, r = ip * (40 + hr(m, 8) * 60);
      if (((lt / 40) | 0) % 3 !== m % 3) star(T.x + Math.cos(ang) * r, T.y + Math.sin(ang) * r, 5 * (1 - ip) + 2, VOLT[m % 3]);
    }
  },
  gale: function (S, T, lt) {
    var tr = win(lt, 380, IMPACT + 100);
    if (tr > 0 && tr < 1) for (var k = 0; k < 14; k++) {
      var p = (tr * 1.6 + hr(k, 1)) % 1, y = lerp(S.y, T.y, p) - 60 + hr(k, 2) * 120, x = lerp(S.x, T.x, p);
      ctx.fillStyle = WIND[k % 3]; ctx.globalAlpha = 0.85; ctx.fillRect(Math.round(x - 20), Math.round(y), 30 + (hr(k, 3) * 30 | 0), 3); ctx.globalAlpha = 1;
    }
    var ip = win(lt, IMPACT - 150, IMPACT + 900);
    if (ip > 0 && ip < 1) {
      var fade = 1 - win(ip, 0.75, 1);
      ctx.globalAlpha = fade;
      for (var arm = 0; arm < 3; arm++) for (var s = 0; s < 26; s++) {
        var ang = s * 0.32 + arm * 2.094 + lt * 0.012, r = 10 + s * 3.2 * ease(ip * 1.6);
        px(T.x + Math.cos(ang) * r, T.y + 10 + Math.sin(ang) * r * 0.55 - s * 1.5, 6 - s / 7, WIND[(s + arm) % 3]);
      }
      ctx.globalAlpha = 1;
    }
  },
  glitch: function (S, T, lt) {
    var tr = win(lt, 380, IMPACT);
    if (tr > 0 && tr < 1) for (var k = 0; k < 16; k++) {
      var f = ((lt / 50) | 0) + k, p = clamp(tr + (hr(f, 1) - 0.5) * 0.3, 0, 1);
      ctx.fillStyle = GLITCH[k % 4]; ctx.fillRect(Math.round(lerp(S.x, T.x, p) + (hr(f, 2) - 0.5) * 50), Math.round(lerp(S.y, T.y, p) + (hr(f, 3) - 0.5) * 60), 4 + (hr(f, 4) * 16 | 0), 4 + (hr(f, 5) * 6 | 0));
    }
    if (live(lt, IMPACT - 120, IMPACT + 800)) {
      var fr = (lt / 45) | 0;
      for (var m = 0; m < 12; m++) { ctx.fillStyle = GLITCH[(m + fr) % 4]; ctx.globalAlpha = 0.85; ctx.fillRect(Math.round(T.x - 90 + hr(fr, m) * 180), Math.round(T.y - 80 + hr(fr, m + 20) * 160), 6 + (hr(fr, m + 40) * 40 | 0), 3 + (hr(fr, m + 60) * 8 | 0)); }
      ctx.globalAlpha = 0.22; ctx.fillStyle = '#000';
      for (var y = 0; y < 350; y += 4) ctx.fillRect(0, y + (fr % 2) * 2, W, 1);
      ctx.globalAlpha = 1;
      if (fr % 4 !== 0) text(['ERR0R', 'NaN', 'SEGFAULT', '0xDEAD'][fr % 4], T.x + (hr(fr, 9) - 0.5) * 80, T.y - 70, { size: 13, color: GLITCH[fr % 3] });
    }
  },
  neutral: function (S, T, lt) {
    var tr = ease(win(lt, 500, IMPACT));
    if (live(lt, 500, IMPACT)) for (var k = 0; k < 5; k++) px(lerp(S.x, T.x, tr - k * 0.04), lerp(S.y, T.y, tr - k * 0.04), 8 - k, '#ffffff');
    var ip = win(lt, IMPACT, IMPACT + 650);
    if (ip > 0 && ip < 1) {
      for (var m = 0; m < 7; m++) { var a = m / 7 * Math.PI * 2 + 0.3, r = 18 + ip * 70; star(T.x + Math.cos(a) * r, T.y + Math.sin(a) * r * 0.8, 9 * (1 - ip) + 2, m % 2 ? '#ffd84a' : '#ffffff'); }
      if (ip < 0.5) text('POW!', T.x, T.y - 40 - ip * 20, { size: 22, color: '#ffd84a', align: 'center' });
    }
  }
};

function sparkleAura(c, lt, color, until) {
  var p = win(lt, 200, until);
  if (p <= 0 || p >= 1) return;
  var fade = 1 - win(p, 0.8, 1);
  ctx.globalAlpha = fade;
  for (var k = 0; k < 14; k++) {
    var a = k / 14 * Math.PI * 2 + lt * 0.004, r = 70 + Math.sin(lt * 0.01 + k) * 10;
    var tw = ((lt / 90 | 0) + k) % 3;
    star(c.x + Math.cos(a) * r, c.y + Math.sin(a) * r * 0.75 - p * 20, tw === 0 ? 7 : 4, tw ? color : '#ffffff');
  }
  for (var u = 0; u < 3; u++) { var y = c.y + 40 - ((lt * 0.12 + u * 40) % 110); ctx.fillStyle = color; ctx.fillRect(c.x - 70 + u * 70, y, 6, 14); ctx.fillRect(c.x - 74 + u * 70, y + 4, 14, 4); }
  ctx.globalAlpha = 1;
}
function healFx(c, lt, t0) {
  var p = win(lt, t0, t0 + 1000);
  if (p <= 0 || p >= 1) return;
  for (var k = 0; k < 10; k++) {
    var q = (p * 1.4 - hr(k, 1) * 0.4); if (q < 0 || q > 1) continue;
    var x = c.x - 60 + hr(k, 2) * 120, y = c.y + 50 - q * 120;
    ctx.globalAlpha = 1 - q; ctx.fillStyle = '#7dff8a';
    ctx.fillRect(Math.round(x - 6), Math.round(y - 2), 12, 4); ctx.fillRect(Math.round(x - 2), Math.round(y - 6), 4, 12);
  }
  ctx.globalAlpha = 1;
}
function floatNum(str, c, lt, t0, color, size) {
  var p = win(lt, t0, t0 + 1000);
  if (p <= 0 || p >= 1) return;
  ctx.globalAlpha = 1 - p * p;
  var pop = 1 + 0.4 * (1 - win(p, 0, 0.15));
  text(str, c.x, c.y - 70 - p * 44, { size: Math.round((size || 22) * pop), color: color, align: 'center', lw: 5 });
  ctx.globalAlpha = 1;
}
function statusFx(status, c, lt) {
  var p = win(lt, 100, 1100);
  if (p <= 0 || p >= 1) return;
  var k, x, y;
  if (status === 'burn') { for (k = 0; k < 10; k++) px(c.x - 50 + k * 11, c.y + 40 - ((p * 120 + hr(k, 1) * 60) % 80), 8, FIRE[k % 4]); }
  else if (status === 'soak') { for (k = 0; k < 12; k++) { y = c.y - 80 + ((p * 200 + hr(k, 1) * 120) % 150); px(c.x - 60 + k * 11, y, 5, WATER[1]); px(c.x - 60 + k * 11, y + 5, 3, WATER[2]); } }
  else if (status === 'root') { for (k = 0; k < 6; k++) for (y = 0; y < 60 * ease(p * 2); y += 4) px(c.x - 60 + k * 24 + Math.sin(y * 0.2 + k) * 6, c.y + 70 - y, 6, LEAF[(k + (y / 12 | 0)) % 3]); }
  else if (status === 'thorns') { for (k = 0; k < 8; k++) { var ta = k / 8 * Math.PI * 2; for (var q = 0; q < 3; q++) px(c.x + Math.cos(ta) * (40 + q * 8 + p * 20), c.y + Math.sin(ta) * (34 + q * 7 + p * 16), 8 - q * 2, LEAF[q]); } }
  else if (status === 'stun') { for (k = 0; k < 5; k++) { var a = k / 5 * Math.PI * 2 + lt * 0.008; star(c.x + Math.cos(a) * 46, c.y - 70 + Math.sin(a) * 12, 6, k % 2 ? '#ffd84a' : '#ffffff'); } }
  else { for (k = 0; k < 6; k++) star(c.x - 50 + k * 20, c.y - 60 + Math.sin(lt * 0.01 + k) * 10, 5, '#ffffff'); }
}

// ---------------------------------------------------------------- banners
function effLabel(m) {
  if (typeof m !== 'number' || m === 1) return null;
  if (m >= 2) return ['SUPER EFFECTIVE!', '#ffd84a'];
  if (m > 1) return ['GLITCHY! ×' + m, '#ff3fd0'];
  if (m <= 0.25) return ['HOPELESS… ×' + m, '#9aa3b5'];
  return ['not very effective… ×' + m, '#d8d0c0'];
}
function banner(str, y, color, lt, t0, t1, size) {
  var p = win(lt, t0, t1);
  if (p <= 0 || p >= 1) return;
  var pop = p < 0.12 ? 0.6 + 0.4 * (p / 0.12) + 0.15 * Math.sin(p / 0.12 * Math.PI) : 1;
  var alpha = 1 - win(p, 0.85, 1);
  ctx.save(); ctx.globalAlpha = alpha; ctx.translate(W / 2, y); ctx.scale(pop, pop);
  text(str, 0, 0, { size: size || 26, color: color, align: 'center', baseline: 'middle', lw: 7 });
  ctx.restore();
}
function announce(e, lt) {
  var p = win(lt, 0, 1700);
  if (p <= 0 || p >= 1 || !e.skill_name) return;
  var s = (e.actor === 'a' || e.actor === 'b') ? e.actor : 'a';
  var label = short(nameOf(s), 14) + ' used ' + short(e.skill_name, 22) + '!';
  ctx.font = 'bold 15px ' + FONT;
  var w = ctx.measureText(label).width + 28, x = W / 2 - w / 2, y = 92;
  ctx.globalAlpha = 1 - win(p, 0.88, 1);
  box(Math.round(x), y, Math.round(w), 30, '#211e2f', elColor(e.element || 'neutral'));
  text(label, W / 2, y + 20, { size: 15, align: 'center', outline: null });
  ctx.globalAlpha = 1;
}

// ---------------------------------------------------------------- panels & ticker
var STATUS_COLORS = { burn: '#ff8a1f', soak: '#4da8f0', root: '#4cbb5a', stun: '#ffd84a' };
function hpWindow(st) {
  if (!st) return [0, 1];
  var e = st.e;
  if (e.type === 'move') return isAttack(e) ? [IMPACT, IMPACT + 500] : [500, 1000];
  if (e.type === 'status') return [300, 800];
  return [0, 400];
}
function drawPanel(s, st, lt) {
  var w = 262, h = 68, x = s === 'a' ? 12 : W - 12 - w, y = 12;
  box(x, y, w, h, 'rgba(33,30,47,0.92)', elColor(elOf(s)));
  text(short(nameOf(s), 15), x + 12, y + 22, { size: 15 });
  text('Lv ' + num(SNAP[s].level, 1), x + w - 12, y + 22, { size: 13, align: 'right', color: '#ffd84a' });
  var hw = hpWindow(st), p = st ? ease(win(lt, hw[0], hw[1])) : 1;
  var hp = st ? lerp(st.hp0[s], st.hp1[s], p) : MAXHP[s];
  var sh = st ? lerp(st.sh0[s], st.sh1[s], p) : 0;
  var frac = clamp(hp / MAXHP[s], 0, 1);
  var bx = x + 12, by = y + 32, bw = w - 24;
  ctx.fillStyle = '#1c1a28'; ctx.fillRect(bx, by, bw, 12);
  ctx.fillStyle = '#3a3550'; ctx.fillRect(bx + 2, by + 2, bw - 4, 8);
  ctx.fillStyle = frac > 0.5 ? '#5ee07a' : frac > 0.2 ? '#ffd84a' : '#ff5b6b';
  ctx.fillRect(bx + 2, by + 2, Math.round((bw - 4) * frac), 8);
  ctx.fillStyle = 'rgba(255,255,255,0.35)'; ctx.fillRect(bx + 2, by + 2, Math.round((bw - 4) * frac), 2);
  if (sh > 0.5) { ctx.fillStyle = '#a6f4ff'; ctx.fillRect(bx + 2, by + 9, Math.round((bw - 4) * clamp(sh / MAXHP[s], 0, 1)), 3); }
  text(Math.max(0, Math.round(hp)) + '/' + MAXHP[s] + (sh > 0.5 ? '  +' + Math.round(sh) + ' shield' : ''), bx, by + 28, { size: 11, weight: 'normal', outline: null, color: '#d8d2ee' });
  var sx = x + w - 12;
  ((st && st.status[s]) || []).slice().reverse().forEach(function (k) {
    var lbl = String(k).slice(0, 4).toUpperCase(); ctx.font = 'bold 10px ' + FONT;
    var tw = ctx.measureText(lbl).width + 10; sx -= tw;
    box(Math.round(sx), by + 17, Math.round(tw), 15, STATUS_COLORS[k] || '#b4b4c0', '#1c1a28');
    text(lbl, sx + tw / 2, by + 28, { size: 10, align: 'center', outline: null, color: '#1c1a28' });
    sx -= 4;
  });
}
function wrap(str, maxw) {
  var words = String(str).split(/\s+/), lines = [], line = '';
  words.forEach(function (w) { var test = line ? line + ' ' + w : w; if (ctx.measureText(test).width > maxw && line) { lines.push(line); line = w; } else line = test; });
  if (line) lines.push(line);
  return lines;
}
function drawTicker(st, lt) {
  ctx.fillStyle = '#1c1a28'; ctx.fillRect(0, 350, W, 70);
  ctx.fillStyle = '#211e2f'; ctx.fillRect(4, 354, W - 8, 62);
  if (!st) return;
  var e = st.e, round = num(e.round, 0);
  if (round) { box(12, 362, 44, 22, '#3a3550', '#1c1a28'); text('R' + round, 34, 378, { size: 12, align: 'center', outline: null, color: '#ffd84a' }); }
  var str = String(e.text || ''), shown = str.slice(0, Math.floor(lt / 16));
  ctx.font = 'normal 14px ' + FONT;
  wrap(shown, W - 96).slice(0, 3).forEach(function (line, i) { text(line, 68, 376 + i * 17, { size: 14, weight: 'normal', outline: null, color: '#f2eefc' }); });
}

// ---------------------------------------------------------------- creatures
function drawCreature(s, st, lt, t) {
  if (st && st.i > FAINT[s]) return;
  var e = st ? st.e : null, dir = dirOf(s), dx = 0, dy = 0, alpha = 1, look = 'normal', glitch = false;
  if (!e || e.type === 'intro') { var ip = ease(win(lt, 0, 900)); dx += (1 - ip) * -dir * 380; }
  if (e && e.type === 'move') {
    var atk = isAttack(e), tgt = (e.target === 'a' || e.target === 'b') ? e.target : other(e.actor);
    if (e.actor === s && atk) { var lp = win(lt, 250, 700); dx += dir * 52 * Math.sin(Math.PI * lp); dy -= 10 * Math.sin(Math.PI * lp); }
    if (e.actor === s && !atk) { var bp = win(lt, 200, 700); dy -= 14 * Math.sin(Math.PI * bp); }
    if (tgt === s && e.actor !== s && atk) {
      if (e.hit === false) { var mp = win(lt, 700, 1200); dx += -dir * 34 * Math.sin(Math.PI * mp); dy -= 12 * Math.sin(Math.PI * mp); }
      else {
        var kp = win(lt, IMPACT, IMPACT + 320);
        if (kp > 0 && kp < 1) { dx += -dir * 16 * Math.sin(Math.PI * kp); if (((lt / 60) | 0) % 2 === 0) look = 'white'; }
        if (e.element === 'glitch' && live(lt, IMPACT - 150, IMPACT + 750)) glitch = true;
      }
    }
  }
  if (e && e.type === 'status' && (e.target === s || (!e.target && e.actor === s)) && num(e.damage, 0) > 0) {
    if (live(lt, 300, 560) && ((lt / 60) | 0) % 2 === 0) look = 'white';
  }
  if (e && e.type === 'faint' && st.i === FAINT[s]) { var fp = win(lt, 300, 1400); dy += ease(fp) * 70; alpha = 1 - fp; look = 'gray'; }
  var set = SPR[s], n = set.normal.length, fi = Math.floor(t / 380) % n;
  var x = Math.round(HOME[s].x + dx), y = Math.round(HOME[s].y + dy);
  ctx.save(); ctx.globalAlpha = alpha * 0.28; ctx.fillStyle = '#000';
  ctx.beginPath(); ctx.ellipse(HOME[s].x + SZ / 2 + dx * 0.6, GROUND[s] - 6, 62, 10, 0, 0, Math.PI * 2); ctx.fill(); ctx.restore();
  ctx.save(); ctx.globalAlpha = alpha;
  if (glitch) {
    var fr = (lt / 45) | 0;
    ctx.globalAlpha = 0.8; ctx.drawImage(set.red[fi], x - 8, y, SZ, SZ); ctx.drawImage(set.cyan[fi], x + 8, y, SZ, SZ); ctx.globalAlpha = 1;
    for (var band = 0; band < 8; band++) {
      var off = (hr(fr, band) - 0.5) * (hr(fr, band + 9) > 0.6 ? 40 : 6);
      ctx.drawImage(set.normal[fi], 0, band * 4, 32, 4, x + off, y + band * 4 * PX, SZ, 4 * PX);
    }
  } else {
    ctx.drawImage(set[look][fi], x, y, SZ, SZ);
  }
  ctx.restore();
  var shp = st ? lerp(st.sh0[s], st.sh1[s], ease(win(lt, hpWindow(st)[0], hpWindow(st)[1]))) : 0;
  if (shp > 0.5) bubble({ x: x + SZ / 2, y: y + SZ / 2 + 8 }, 92, 0.75);
}

// ---------------------------------------------------------------- event fx
function drawEventFx(st, lt) {
  var e = st.e;
  if (e.type === 'move') {
    var s = (e.actor === 'a' || e.actor === 'b') ? e.actor : 'a';
    var tg = (e.target === 'a' || e.target === 'b') ? e.target : other(s);
    var S = center(s), T = center(tg), el = FX[e.element] ? e.element : 'neutral';
    if (isAttack(e)) {
      if (e.hit === false) {
        var Tm = { x: T.x + dirOf(s) * 120, y: T.y - 40 };
        FX[el](S, Tm, Math.min(lt, IMPACT - 1));
        floatNum('whiff~', { x: T.x, y: T.y + 10 }, lt, 900, '#c9c2e0', 20);
        banner('MISS', 200, '#c9c2e0', lt, 950, 1700, 24);
      } else {
        FX[el](S, T, lt);
        if (num(e.damage, 0) > 0) floatNum('-' + e.damage, T, lt, IMPACT, e.crit ? '#ffd84a' : '#ffffff', e.crit ? 30 : 24);
        var lab = effLabel(e.effectiveness);
        if (e.crit) banner('CRITICAL HIT!', lab ? 168 : 196, '#ff9f43', lt, IMPACT + 20, IMPACT + 900, 22);
        if (lab) banner(lab[0], 204, lab[1], lt, IMPACT + 60, IMPACT + 1100, lab[0].length > 18 ? 20 : 28);
        if (num(e.heal, 0) > 0) { healFx(S, lt, IMPACT + 200); floatNum('+' + e.heal, S, lt, IMPACT + 200, '#7dff8a', 22); }
      }
    } else {
      var gained = st.sh1[s] - st.sh0[s];
      sparkleAura(S, lt, elColor(e.element || 'neutral'), 1500);
      if (gained > 0) { var bp = ease(win(lt, 300, 800)); if (lt < 1000) bubble(S, 40 + 52 * bp, 0.9); floatNum('+' + Math.round(gained) + ' shield', S, lt, 600, '#a6f4ff', 18); }
      if (num(e.heal, 0) > 0) { healFx(S, lt, 300); floatNum('+' + e.heal, S, lt, 500, '#7dff8a', 24); }
    }
  } else if (e.type === 'status') {
    var who = (e.target === 'a' || e.target === 'b') ? e.target : (e.actor === 'a' || e.actor === 'b') ? e.actor : null;
    if (who && FAINT[who] >= st.i) {
      var kind = statusList(e)[0] || '';
      if (kind !== 'stat_end' && kind !== 'regen') statusFx(kind, center(who), lt);
      if (num(e.damage, 0) > 0) floatNum('-' + e.damage, center(who), lt, 300, STATUS_COLORS[kind] || '#ffffff', 20);
      if (num(e.heal, 0) > 0) { healFx(center(who), lt, 200); floatNum('+' + e.heal, center(who), lt, 300, '#7dff8a', 20); }
    }
  } else if (e.type === 'faint') {
    banner('K.O.!', 200, '#ff5b6b', lt, 250, 1700, 40);
  } else if (e.type === 'intro') {
    banner('VS', 200, '#ffd84a', lt, 500, 2300, 56);
    banner(elOf('a').toUpperCase() + '  ·  ' + elOf('b').toUpperCase(), 246, '#f2eefc', lt, 800, 2300, 15);
  }
}
function shakeAt(st, lt) {
  if (!st) return [0, 0];
  var e = st.e, amp = 0, p = 1;
  if (e.type === 'move' && isAttack(e) && e.hit !== false) {
    amp = (e.crit ? 5 : 2) + (e.element === 'stone' ? 7 : 0) + (num(e.effectiveness, 1) >= 2 ? 2 : 0);
    p = win(lt, IMPACT, IMPACT + 450);
  } else if (e.type === 'faint') { amp = 4; p = win(lt, 250, 650); }
  if (p <= 0 || p >= 1) return [0, 0];
  var a = amp * (1 - p);
  return [Math.round(Math.sin(lt * 0.9) * a), Math.round(Math.cos(lt * 1.3) * a * 0.6)];
}
function flashAt(st, lt) {
  if (!st || st.e.type !== 'move' || st.e.hit === false || !isAttack(st.e)) return 0;
  var f = 0;
  if (st.e.crit) f = Math.max(f, 0.6 * (1 - win(lt, IMPACT, IMPACT + 220)) * (lt >= IMPACT ? 1 : 0));
  if (st.e.element === 'volt') f = Math.max(f, 0.45 * (1 - win(lt, IMPACT - 60, IMPACT + 200)) * (lt >= IMPACT - 60 ? 1 : 0));
  return f;
}

// ---------------------------------------------------------------- winner
var CONFETTI = ['#ff5b6b', '#ffd84a', '#5ee07a', '#4da8f0', '#a66cff', '#ffffff', '#ff9fc8'];
function drawWinner(wt) {
  var p = win(wt, 0, 600);
  ctx.fillStyle = 'rgba(12,10,20,' + (0.62 * p) + ')'; ctx.fillRect(0, 0, W, H);
  var set = SPR[WINNER], img = set.normal[Math.floor(wt / 300) % set.normal.length];
  var big = 32 * 7, bounce = Math.abs(Math.sin(wt * 0.006)) * 14;
  ctx.save(); ctx.globalAlpha = p;
  ctx.fillStyle = 'rgba(255,216,74,0.18)'; ctx.beginPath(); ctx.arc(W / 2, 222, 130 + Math.sin(wt * 0.004) * 6, 0, Math.PI * 2); ctx.fill();
  for (var r = 0; r < 12; r++) { var a = r / 12 * Math.PI * 2 + wt * 0.0006; ctx.fillStyle = 'rgba(255,216,74,0.10)'; ctx.beginPath(); ctx.moveTo(W / 2, 222); ctx.arc(W / 2, 222, 300, a, a + 0.12); ctx.fill(); }
  ctx.drawImage(img, Math.round(W / 2 - big / 2), Math.round(110 - bounce), big, big);
  ctx.restore();
  for (var k = 0; k < 90; k++) {
    var sp = 0.05 + hr(k, 1) * 0.07, x = (hr(k, 2) * W + Math.sin(wt * 0.003 + k) * 24) % W;
    var y = ((hr(k, 3) * H * 1.5 + wt * sp) % (H + 40)) - 20;
    ctx.save(); ctx.translate(x, y); ctx.rotate(wt * 0.005 * (hr(k, 4) - 0.5) * 4 + k);
    ctx.fillStyle = CONFETTI[k % CONFETTI.length]; ctx.fillRect(-4, -2, 8, 4); ctx.restore();
  }
  banner('WINNER!', 64, '#ffd84a', wt, 150, 1e9, 40);
  if (wt > 500) {
    text(short(nameOf(WINNER), 22), W / 2, 370, { size: 26, align: 'center', color: '#ffffff', lw: 6 });
    var sub = (SNAP[WINNER].trainer ? 'trained by ' + short(SNAP[WINNER].trainer, 20) + ' · ' : '') + 'won in ' + num(B.rounds, 0) + ' rounds';
    text(sub, W / 2, 396, { size: 13, align: 'center', color: '#d8d2ee', weight: 'normal', lw: 4 });
  }
}

// ---------------------------------------------------------------- main render
function render(t) {
  ctx.setTransform(RES, 0, 0, RES, 0, 0);
  ctx.imageSmoothingEnabled = false;
  var st = locate(t), lt = st ? t - st.start : t;
  var sh = shakeAt(st, lt);
  ctx.save(); ctx.translate(sh[0], sh[1]);
  ctx.drawImage(BG, 0, 0);
  var order = (st && st.e.type === 'move' && st.e.actor === 'b') ? ['a', 'b'] : ['b', 'a'];
  order.forEach(function (s) { drawCreature(s, st, lt, t); });
  if (st) drawEventFx(st, lt);
  ctx.restore();
  var fl = flashAt(st, lt);
  if (fl > 0) { ctx.fillStyle = 'rgba(255,255,255,' + fl + ')'; ctx.fillRect(0, 0, W, 350); }
  SIDES.forEach(function (s) { drawPanel(s, st, lt); });
  if (st && st.e.type === 'move') announce(st.e, lt);
  drawTicker(st, lt);
  if (t >= BATTLE_END) drawWinner(t - BATTLE_END);
}

// ---------------------------------------------------------------- controls
var t = 0, playing = true, speed = 1, last = null, recorder = null;
var playBtn = document.getElementById('play'), restartBtn = document.getElementById('restart');
var speedBtn = document.getElementById('speed'), videoBtn = document.getElementById('video');
var fill = document.getElementById('fill'), noteEl = document.getElementById('note');
function note(msg) { noteEl.textContent = msg || ''; }
function sync() { playBtn.textContent = playing ? '⏸ Pause' : '▶ Play'; speedBtn.textContent = 'Speed ' + speed + '×'; }
playBtn.addEventListener('click', function () { if (!playing && t >= TOTAL) t = 0; playing = !playing; sync(); });
restartBtn.addEventListener('click', function () { t = 0; playing = true; sync(); });
speedBtn.addEventListener('click', function () { speed = speed === 1 ? 2 : 1; sync(); });
document.getElementById('progress').addEventListener('click', function (ev) {
  if (recorder) return;
  var r = this.getBoundingClientRect(); t = clamp((ev.clientX - r.left) / r.width, 0, 1) * TOTAL; sync();
});
var m = /[#&?]t=(\d+)/.exec(location.hash || '');
if (m) { t = clamp(parseInt(m[1], 10), 0, TOTAL); playing = false; }

var canRecord = !!(cv.captureStream && window.MediaRecorder);
if (!canRecord) { videoBtn.disabled = true; videoBtn.title = 'Video export needs MediaRecorder (Chrome, Edge or Firefox).'; }
function fileName() {
  var slug = (nameOf('a') + '-vs-' + nameOf('b')).toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60);
  return 'promptlings-' + (slug || 'battle') + '.webm';
}
function startRecording() {
  if (!canRecord || recorder) return;
  var mime = '', types = ['video/webm;codecs=vp9', 'video/webm;codecs=vp8', 'video/webm'];
  for (var i = 0; i < types.length; i++) { if (!MediaRecorder.isTypeSupported || MediaRecorder.isTypeSupported(types[i])) { mime = types[i]; break; } }
  var rec, chunks = [];
  try {
    var stream = cv.captureStream(30);
    rec = new MediaRecorder(stream, mime ? { mimeType: mime, videoBitsPerSecond: 6000000 } : {});
  } catch (err) { note('Recording is not available here: ' + (err && err.message ? err.message : err)); return; }
  rec.ondataavailable = function (ev) { if (ev.data && ev.data.size) chunks.push(ev.data); };
  rec.onstop = function () {
    videoBtn.disabled = false; videoBtn.textContent = '⬇ Download video';
    if (!chunks.length) { note('Recording produced no data - try again with the tab in the foreground.'); return; }
    var blob = new Blob(chunks, { type: 'video/webm' }), url = URL.createObjectURL(blob);
    var a = document.createElement('a'); a.href = url; a.download = fileName();
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(function () { URL.revokeObjectURL(url); }, 30000);
    note('Saved ' + a.download + ' (' + Math.round(blob.size / 1024) + ' KB).');
  };
  rec.onerror = function () { note('Recording failed.'); };
  recorder = rec; t = 0; playing = true; sync();
  rec.start(250);
  videoBtn.disabled = true; videoBtn.textContent = '● Recording…';
  note('Recording the whole battle - keep this tab visible until it finishes.');
}
function stopRecording() { var r = recorder; recorder = null; if (r && r.state !== 'inactive') r.stop(); }
videoBtn.addEventListener('click', startRecording);

function frame(now) {
  if (last === null) last = now;
  var dt = Math.min(100, now - last); last = now;
  if (playing) {
    t += dt * speed;
    if (t >= TOTAL) { t = TOTAL; playing = false; sync(); if (recorder) stopRecording(); }
  }
  render(t);
  fill.style.width = (100 * t / TOTAL).toFixed(2) + '%';
  requestAnimationFrame(frame);
}
sync();
render(t);
requestAnimationFrame(frame);
})();
</script>
</body>
</html>
"""
