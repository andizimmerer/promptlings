// Pixel rendering: sprites from the server's palette-indexed frames, the
// animated creature stage (idle bob, blink, element particles), pixel icons,
// a 5x7 bitmap font and the hatching egg.

import { h, svg } from "./ui.js";

const REDUCED = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// ---- sprites ----------------------------------------------------------------

/** {palette, alphabet, frames:[rows]} -> array of 2D grids ("#hex" | null). */
export function decodeSprite(payload) {
  if (!payload || !payload.frames) return [];
  const idx = {};
  [...payload.alphabet].forEach((ch, i) => { idx[ch] = payload.palette[i]; });
  return payload.frames.map((rows) => rows.map((row) => [...row].map((ch) => (ch === "." ? null : idx[ch] || null))));
}

export function drawGrid(ctx, grid, scale = 1, ox = 0, oy = 0) {
  for (let y = 0; y < grid.length; y++) {
    const row = grid[y];
    for (let x = 0; x < row.length; x++) {
      if (row[x]) {
        ctx.fillStyle = row[x];
        ctx.fillRect(ox + x * scale, oy + y * scale, scale, scale);
      }
    }
  }
}

/** A static (non-animated) sprite canvas; CSS decides its display size. */
export function spriteCanvas(payload, cls = "sprite") {
  const grids = decodeSprite(payload);
  const n = grids[0] ? grids[0].length : 32;
  const c = h("canvas", { class: cls, width: n, height: n, role: "img", "aria-hidden": "true" });
  if (grids[0]) drawGrid(c.getContext("2d"), grids[0]);
  return c;
}

// ---- animation loop ----------------------------------------------------------

const live = new Set();
let rafId = null;

function tick(now) {
  for (const item of live) {
    if (!item.root.isConnected) { live.delete(item); continue; }
    item.step(now);
  }
  rafId = live.size ? requestAnimationFrame(tick) : null;
}

function register(item) {
  live.add(item);
  if (rafId === null) rafId = requestAnimationFrame(tick);
}

// ---- element particles ------------------------------------------------------

const PARTICLE_COLORS = {
  ember: ["#ffcc33", "#ff7a2f", "#ff5a1f", "#fff1a8"],
  tide: ["#9fd8ff", "#3d9be9", "#d9f2ff"],
  bloom: ["#4cbb5a", "#8fe07a", "#2f8f3f", "#f6e27a"],
  stone: ["#a08f74", "#c9b99a", "#7b6c56"],
  volt: ["#f5c518", "#fff38a", "#ffffff"],
  gale: ["#8fd8cf", "#e6fffb", "#b8a6e8"],
  glitch: ["#d63fa8", "#2ef2ff", "#ff3fd0"],
  neutral: ["#b4b4c0", "#ffffff"],
};

class Particles {
  constructor(element, w, h) {
    this.element = PARTICLE_COLORS[element] ? element : "neutral";
    this.colors = PARTICLE_COLORS[this.element];
    this.w = w;
    this.h = h;
    this.items = [];
    this.max = REDUCED ? 6 : 26;
    this.bolt = 0;
  }

  spawn() {
    const { w, h, element } = this;
    const c = this.colors[Math.floor(Math.random() * this.colors.length)];
    const p = { x: Math.random() * w, y: h * (0.55 + Math.random() * 0.45), vx: 0, vy: 0, life: 0,
                max: 90 + Math.random() * 120, c, s: Math.random() < 0.3 ? 2 : 1, phase: Math.random() * 6.28 };
    if (element === "ember") { p.vy = -0.25 - Math.random() * 0.35; p.x = w * (0.2 + Math.random() * 0.6); }
    else if (element === "tide") { p.vy = -0.18 - Math.random() * 0.2; p.s = Math.random() < 0.5 ? 2 : 1; }
    else if (element === "bloom") { p.y = Math.random() * h * 0.4; p.vy = 0.15 + Math.random() * 0.15; p.vx = 0.1 + Math.random() * 0.2; p.x = Math.random() * w * 0.8; }
    else if (element === "stone") { p.vy = -0.06 - Math.random() * 0.08; p.s = Math.random() < 0.4 ? 2 : 1; p.y = h * (0.7 + Math.random() * 0.3); }
    else if (element === "volt") { p.vx = (Math.random() - 0.5) * 0.9; p.vy = (Math.random() - 0.5) * 0.9; p.max = 25 + Math.random() * 30; p.y = h * Math.random(); }
    else if (element === "gale") { p.x = -4; p.y = h * (0.15 + Math.random() * 0.7); p.vx = 0.5 + Math.random() * 0.6; p.len = 3 + Math.floor(Math.random() * 6); }
    else if (element === "glitch") { p.vx = 0; p.vy = 0; p.max = 10 + Math.random() * 25; p.y = Math.random() * h; p.s = 1 + Math.floor(Math.random() * 3); }
    else { p.vy = -0.12 - Math.random() * 0.1; }
    this.items.push(p);
  }

  draw(ctx) {
    const { w, h } = this;
    ctx.clearRect(0, 0, w, h);
    if (this.items.length < this.max && Math.random() < (REDUCED ? 0.05 : 0.45)) this.spawn();
    for (const p of this.items) {
      p.life++;
      p.x += p.vx + (this.element === "tide" || this.element === "bloom" ? Math.sin(p.life / 14 + p.phase) * 0.18 : 0);
      p.y += p.vy;
      const fade = Math.min(1, p.life / 12, (p.max - p.life) / 20);
      ctx.globalAlpha = Math.max(0, fade) * (this.element === "stone" ? 0.7 : 0.95);
      ctx.fillStyle = p.c;
      if (this.element === "gale") {
        ctx.fillRect(Math.round(p.x), Math.round(p.y), p.len, 1);
      } else if (this.element === "tide" && p.s === 2) {
        const x = Math.round(p.x), y = Math.round(p.y);
        ctx.fillRect(x, y - 1, 2, 1); ctx.fillRect(x - 1, y, 1, 2); ctx.fillRect(x + 2, y, 1, 2); ctx.fillRect(x, y + 2, 2, 1);
      } else if (this.element === "ember" && Math.random() < 0.08) {
        // flicker: skip a frame
      } else {
        ctx.fillRect(Math.round(p.x), Math.round(p.y), p.s, p.s);
      }
    }
    if (this.element === "volt" && !REDUCED) this.drawBolt(ctx);
    ctx.globalAlpha = 1;
    this.items = this.items.filter((p) => p.life < p.max && p.y > -4 && p.y < h + 4 && p.x < w + 8);
  }

  drawBolt(ctx) {
    if (this.bolt <= 0 && Math.random() < 0.012) this.bolt = 6;
    if (this.bolt > 0) {
      this.bolt--;
      ctx.globalAlpha = this.bolt / 6;
      ctx.fillStyle = "#fff38a";
      let x = this.boltX = this.bolt === 5 ? Math.floor(this.w * (0.15 + Math.random() * 0.7)) : (this.boltX || 10);
      for (let y = 0; y < this.h * 0.5; y++) {
        if (y % 3 === 0) x += Math.random() < 0.5 ? -1 : 1;
        ctx.fillRect(x, y, 1, 1);
      }
    }
  }
}

// ---- the creature stage --------------------------------------------------------

/**
 * An animated creature: element glow + particles behind a pixel sprite that
 * breathes (frame bob) and blinks. `size` is the CSS pixel size of the sprite.
 */
export class Creature {
  constructor({ sprite, element = "neutral", color = "#b4b4c0", size = 256, particles = true, label = "" }) {
    this.size = size;
    this.root = h("div", { class: "stage", style: { "--el": color, "--sprite-size": size + "px" },
                           role: "img", "aria-label": label || "Pixel creature" });
    this.glow = h("div", { class: "stage-glow" });
    this.fx = h("canvas", { class: "stage-fx", width: 96, height: 96, "aria-hidden": "true" });
    this.canvas = h("canvas", { class: "stage-sprite", width: 32, height: 32, "aria-hidden": "true" });
    this.shadow = h("div", { class: "stage-shadow" });
    if (particles) this.root.append(this.glow, this.fx);
    else this.root.append(this.glow);
    this.root.append(h("div", { class: "stage-float" }, this.canvas), this.shadow);
    this.ctx = this.canvas.getContext("2d");
    this.fxCtx = this.fx.getContext("2d");
    this.particles = particles ? new Particles(element, 96, 96) : null;
    this.frame = -1;
    this.offset = Math.random() * 4000;
    this.setSprite(sprite);
    register(this);
  }

  setSprite(sprite) {
    this.grids = decodeSprite(sprite);
    const n = this.grids[0] ? this.grids[0].length : 32;
    if (this.canvas.width !== n) { this.canvas.width = n; this.canvas.height = n; }
    this.frame = -1;
    this.step(performance.now());
  }

  setElement(element, color) {
    this.root.style.setProperty("--el", color);
    if (this.particles && this.particles.element !== element) this.particles = new Particles(element, 96, 96);
  }

  step(now) {
    const t = now + this.offset;
    if (this.grids.length) {
      const bob = Math.floor(t / 650) % 2;
      const blink = this.grids.length >= 4 && t % 4200 < 180;
      const f = Math.min(this.grids.length - 1, blink ? 3 : bob);
      if (f !== this.frame) {
        this.frame = f;
        this.ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
        drawGrid(this.ctx, this.grids[f]);
      }
    }
    if (this.particles && (!this.lastFx || now - this.lastFx > 33)) {
      this.lastFx = now;
      this.particles.draw(this.fxCtx);
    }
  }
}

/** Small animated sprite without particles (cards, lists). */
export function miniCreature(sprite, size = 96, element, color) {
  return new Creature({ sprite, element, color, size, particles: false }).root;
}

// ---- pixel icons ------------------------------------------------------------------

const ICONS = {
  ember: "...1.......11.....111.....1121...112211..122221..122221...1111..",
  tide: "...11......11.....1111....111111.11211111112111111.111111...1111..",
  bloom: "......11....1111...11121..111211.1112111.1121111.12111...1.......",
  stone: "..........1111....111111.11211111121111111111111.111111.........",
  volt: "....111....111....111....111111....111....111....11.....1.......",
  gale: ".........11111........1.111111...........1111111.........111.....",
  glitch: "11.1..111..11..1.11..11.1.1.11.111..1.11.1.11.1.1..1..1111.11.1.",
  neutral: "...11......11...11111111.111111...1111...11..11.11....11........",
  home: "...11......1111....111111.11111111.1....1..1.11.1..1.11.1..111111.",
  skills: "..111.....111......1.....11111...1...1..111.111.111.111.........",
  usage: "......11......11...11.11...11.1111.11.1111.11.1111.11.1111111111",
  arena: "1......1.1....1...1..1.....11......11.....1..1..11....1111....11",
  battles: "111111111......11.11...11.1111.11.1111.11.11...11......111111111",
  sun: "...11....1....1...1111..1.1111.11.1111.1..1111...1....1....11...",
  moon: "..1111...11.....11......11......11......11....1..111111...1111..",
  play: ".........11......1111....111111..111111..1111....11.............",
  egg: "...11.....1111...111111..112111.1111111111211111.111111...1111..",
  swords: "1......1.1....1...1..1.....11......11.....1..1..11....1111....11",
};

/** An 8x8 pixel icon as inline SVG (inherits currentColor). */
export function icon(name, cls = "px-icon") {
  const bits = ICONS[name] || ICONS.neutral;
  const rects = [];
  for (let i = 0; i < 64; i++) {
    const b = bits[i];
    if (b === "1" || b === "2") {
      rects.push(svg("rect", { x: i % 8, y: Math.floor(i / 8), width: 1, height: 1,
                               fill: b === "2" ? "rgba(255,255,255,.75)" : "currentColor" }));
    }
  }
  return svg("svg", { class: cls, viewBox: "0 0 8 8", "shape-rendering": "crispEdges", "aria-hidden": "true" }, rects);
}

export function elementBadge(element, color) {
  return h("span", { class: "badge badge-el", style: { "--el": color } }, icon(element), element);
}

// ---- 5x7 pixel font ---------------------------------------------------------------

const FONT = {
  A: "01110100011000111111100011000110001", B: "11110100011000111110100011000111110",
  C: "01110100011000010000100001000101110", D: "11110100011000110001100011000111110",
  E: "11111100001000011110100001000011111", F: "11111100001000011110100001000010000",
  G: "01110100011000010111100011000101111", H: "10001100011000111111100011000110001",
  I: "01110001000010000100001000010001110", J: "00111000100001000010000101001001100",
  K: "10001100101010011000101001001010001", L: "10000100001000010000100001000011111",
  M: "10001110111010110101100011000110001", N: "10001100011100110101100111000110001",
  O: "01110100011000110001100011000101110", P: "11110100011000111110100001000010000",
  Q: "01110100011000110001101011001001101", R: "11110100011000111110101001001010001",
  S: "01111100001000001110000010000111110", T: "11111001000010000100001000010000100",
  U: "10001100011000110001100011000101110", V: "10001100011000110001100010101000100",
  W: "10001100011000110101101011010101010", X: "10001100010101000100010101000110001",
  Y: "10001100010101000100001000010000100", Z: "11111000010001000100010001000011111",
  0: "01110100011001110101110011000101110", 1: "00100011000010000100001000010001110",
  2: "01110100010000100010001000100011111", 3: "11110000010000101110000010000111110",
  4: "00010001100101010010111110001000010", 5: "11111100001111000001000011000101110",
  6: "00110010001000011110100011000101110", 7: "11111000010001000100010000100001000",
  8: "01110100011000101110100011000101110", 9: "01110100011000101111000010001001100",
  "!": "00100001000010000100001000000000100", "?": "01110100010000100010001000000000100",
  "-": "00000000000000011111000000000000000", ".": "00000000000000000000000000110001100",
  "'": "00100001000100000000000000000000000", " ": "00000000000000000000000000000000000",
  ":": "00000011000110000000011000110000000", "/": "00001000010001000100010001000010000",
};

/** Text drawn in a chunky 5x7 pixel font (SVG, scales crisply). */
export function pixelText(text, { cls = "pixel-text", shadow = true } = {}) {
  const chars = [...String(text).toUpperCase()].map((c) => (FONT[c] ? c : " "));
  const w = Math.max(1, chars.length * 6 - 1);
  const rects = [];
  chars.forEach((c, i) => {
    const bits = FONT[c];
    for (let j = 0; j < 35; j++) {
      if (bits[j] === "1") {
        const x = i * 6 + (j % 5), y = Math.floor(j / 5);
        if (shadow) rects.push(svg("rect", { x: x + 1, y: y + 1, width: 1, height: 1, class: "pt-shadow" }));
        rects.push(svg("rect", { x, y, width: 1, height: 1, class: "pt-fill" }));
      }
    }
  });
  return svg("svg", { class: cls, viewBox: `0 0 ${w + 1} 8`, style: `aspect-ratio: ${w + 1} / 8`, "shape-rendering": "crispEdges", role: "img",
                      "aria-label": String(text) }, rects);
}

// ---- the egg ---------------------------------------------------------------------------

/** A 32x32 egg grid with spots in `spot` color; `crack` 0..3 draws growing cracks. */
export function eggGrid(spot = "#ff7a2f", crack = 0) {
  const g = Array.from({ length: 32 }, () => Array(32).fill(null));
  const cx = 15.5, cy = 18;
  const inside = (x, y) => {
    const ry = y < cy ? 12.5 : 10;
    return ((x - cx) / 9.5) ** 2 + ((y - cy) / ry) ** 2 <= 1;
  };
  for (let y = 0; y < 32; y++) {
    for (let x = 0; x < 32; x++) {
      if (!inside(x, y)) continue;
      const edge = !inside(x - 1, y) || !inside(x + 1, y) || !inside(x, y - 1) || !inside(x, y + 1);
      const shade = x > cx + 4 || y > cy + 6;
      g[y][x] = edge ? "#1a1426" : (x < cx - 4 && y < cy - 4) ? "#ffffff" : shade ? "#e7dcc6" : "#fbf3e2";
    }
  }
  for (const [sx, sy, r] of [[11, 12, 2], [19, 9, 1.5], [20, 18, 2.5], [12, 22, 1.6], [16, 15, 1]]) {
    for (let y = 0; y < 32; y++) for (let x = 0; x < 32; x++) {
      if (g[y][x] && g[y][x] !== "#1a1426" && (x - sx) ** 2 + (y - sy) ** 2 <= r * r) g[y][x] = spot;
    }
  }
  const cracks = [[[9, 17], [11, 15], [13, 17], [15, 15], [17, 17], [19, 15], [21, 17], [23, 15]],
                  [[14, 7], [16, 9], [15, 11], [17, 12]], [[20, 24], [18, 22], [19, 20]]];
  cracks.slice(0, crack).forEach((pts) => {
    for (let i = 0; i + 1 < pts.length; i++) {
      const [x0, y0] = pts[i], [x1, y1] = pts[i + 1];
      const n = Math.max(Math.abs(x1 - x0), Math.abs(y1 - y0));
      for (let k = 0; k <= n; k++) {
        const x = Math.round(x0 + ((x1 - x0) * k) / n), y = Math.round(y0 + ((y1 - y0) * k) / n);
        if (g[y] && g[y][x]) g[y][x] = "#1a1426";
      }
    }
  });
  return g;
}

export function gridCanvas(grid, cls = "sprite") {
  const c = h("canvas", { class: cls, width: grid.length, height: grid.length, "aria-hidden": "true" });
  drawGrid(c.getContext("2d"), grid);
  return c;
}

export { REDUCED };
