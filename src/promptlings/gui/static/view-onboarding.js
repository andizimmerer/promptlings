// Onboarding: pick a starter, name it, design its look (text + chips + pixel
// paint), lock it in, and celebrate the hatch.

import { phoneCard } from "./phone.js";
import { post } from "./api.js";
import { append, busy, cap, clear, confirmDialog, debounce, h, statBar, toast, fill } from "./ui.js";
import { Creature, REDUCED, decodeSprite, drawGrid, elementBadge, eggGrid, gridCanvas, icon, pixelText } from "./pixel.js";

const STEPS = [["pick", "Pick"], ["name", "Name"], ["look", "Look"], ["seal", "Lock in"]];
const SLOT_LABEL = { primary: "Body", secondary: "Belly", accent: "Accent", eyes_color: "Eyes" };
const SLOT_TITLE = { head: "Head", face: "Face", neck: "Neck" };
const ZOOM = 14;

export function renderOnboarding(ctx, r) {
  const sp = ctx.store.species;
  const creature = ctx.store.summary.creature;
  const wiz = {
    step: creature && !creature.sealed ? "look" : "pick",
    species: creature ? creature.species : null,
    name: creature ? creature.name : "",
  };
  if (r.arg && STEPS.some(([k]) => k === r.arg) && (creature || ["pick", "name"].includes(r.arg))) wiz.step = r.arg;
  if (wiz.step === "name" && !wiz.species) wiz.species = sp.starters[0].id;

  const body = h("div", { class: "onboard-body" });
  const stepsEl = h("ol", { class: "steps", "aria-label": "Hatching steps" });
  const page = h("div", { class: "onboard" },
    h("div", { class: "onboard-top" },
      h("span", { class: "brand" }, gridCanvas(eggGrid("#f5c518")), pixelText("Promptlings")),
      stepsEl, phoneCard()),
    body);

  const go = (step) => {
    wiz.step = step;
    fill(stepsEl, STEPS.map(([key, label], i) => {
      const idx = STEPS.findIndex(([k]) => k === wiz.step);
      const cls = i < idx ? "done" : i === idx ? "now" : "";
      return h("li", { class: cls, "aria-current": i === idx ? "step" : null },
        h("span", { class: "dot" }, i < idx ? "✓" : String(i + 1)), h("span", { class: "txt" }, label));
    }));
    const views = { pick: stepPick, name: stepName, look: stepLook, seal: stepSeal };
    fill(body, h("div", { class: "view" }, views[step](ctx, wiz, go)));
    window.scrollTo({ top: 0 });
  };
  go(wiz.step);
  return page;
}

function title(text, sub) {
  return h("div", { class: "onboard-title" }, pixelText(text), sub ? h("p", {}, sub) : null);
}

function starterById(ctx, id) {
  return ctx.store.species.starters.find((s) => s.id === id) || ctx.store.species.starters[0];
}

// ---- 1. pick ---------------------------------------------------------------------------

function stepPick(ctx, wiz, go) {
  const starters = ctx.store.species.starters;
  const maxStat = 110;
  const next = h("button", { class: "btn btn-primary btn-big", disabled: !wiz.species, onclick: () => go("name") }, "Next");
  const hint = h("div", { class: "hint" });
  const cards = starters.map((s) => {
    const card = h("button", {
      class: "starter", "aria-pressed": String(wiz.species === s.id), style: { "--el": s.element_color },
      "aria-label": `${s.name}, ${s.element} element. ${s.blurb}`,
      onclick: () => select(s.id), ondblclick: () => { select(s.id); go("name"); },
    },
      h("div", { class: "starter-art" }, new Creature({ sprite: s.sprite, element: s.element, color: s.element_color, size: 112 }).root),
      h("div", { class: "starter-head" }, h("b", {}, s.name), elementBadge(s.element, s.element_color)),
      h("p", {}, s.blurb),
      h("div", { class: "stats" },
        statBar("HP", s.base.hp, maxStat, s.element_color), statBar("ATK", s.base.atk, maxStat, s.element_color),
        statBar("DEF", s.base.def, maxStat, s.element_color), statBar("SPD", s.base.spd, maxStat, s.element_color)));
    return card;
  });
  const select = (id) => {
    wiz.species = id;
    cards.forEach((c, i) => c.setAttribute("aria-pressed", String(starters[i].id === id)));
    next.disabled = false;
    const s = starterById(ctx, id);
    fill(hint, h("b", {}, s.name), ` · starts with ${s.moves.join(" & ")}`);
  };
  if (wiz.species) select(wiz.species);
  else hint.append("Pick the egg that calls to you. Every starter can learn 13 skills.");
  return h("div", {},
    title("Choose your Promptling!", "Six starters, each with its own element and skill tree. It grows with the tokens you already spend."),
    h("div", { class: "starters", role: "group", "aria-label": "Starters" }, cards),
    h("div", { class: "cta-bar" }, hint, next));
}

// ---- 2. name ----------------------------------------------------------------------------

function stepName(ctx, wiz, go) {
  const s = starterById(ctx, wiz.species);
  const opts = ctx.store.species.options;
  const creature = ctx.store.summary.creature;
  const input = h("input", { class: "input input-big", id: "pl-name", maxlength: String(opts.max_name), autocomplete: "off",
                             value: wiz.name || "", placeholder: s.names[0], spellcheck: "false" });
  const hatchBtn = h("button", { class: "btn btn-primary btn-big", type: "submit" },
    creature && !creature.sealed && creature.species === s.id ? "Next" : "Hatch!");
  const chips = h("div", { class: "chips" }, s.names.map((n) =>
    h("button", { class: "chip", type: "button", onclick: () => { input.value = n; input.focus(); } }, n)));
  const submit = async (e) => {
    e.preventDefault();
    const name = (input.value || s.names[0]).trim();
    try {
      await busy(hatchBtn, (async () => {
        if (creature && !creature.sealed && creature.species === s.id) {
          if (name !== creature.name) await post("/api/customize", { name });
        } else {
          await post("/api/hatch", { species: s.id, name });
        }
        wiz.name = name;
        await ctx.refresh();
      })());
      go("look");
    } catch (err) {
      toast(err.message, "bad");
    }
  };
  return h("div", {},
    title(`Name your ${s.name}`, "Up to 24 characters. Coworkers see it in the arena."),
    h("form", { class: "name-step", onsubmit: submit },
      new Creature({ sprite: s.sprite, element: s.element, color: s.element_color, size: 208, label: s.name }).root,
      h("div", { class: "field" },
        h("label", { class: "label", for: "pl-name" }, "Name"), input,
        h("div", { class: "label", style: { marginTop: ".6rem" } }, "Ideas"), chips,
        h("div", { class: "cta-bar", style: { position: "static" } },
          h("button", { class: "btn btn-ghost", type: "button", onclick: () => go("pick") }, "Back"), hatchBtn))));
}

// ---- 3. look -------------------------------------------------------------------------------

function stepLook(ctx, wiz, go) {
  const opts = ctx.store.species.options;
  const creature = ctx.store.summary.creature;
  const s = starterById(ctx, creature.species);
  const look = { description: creature.description || "", colors: {}, eyes: null, acc: {}, paint: { ...creature.appearance.paint } };
  let latest = null; // last preview result
  const painterName = opts.painter === "codex" ? "Codex" : opts.painter === "claude" ? "Claude" : null;
  const auto = { details: "", keys: [], seq: 0, busy: false, error: "", timer: null }; // automatic painting
  let resumed = Object.keys(look.paint).length > 0; // reopened with paint: its details are painted already

  const stage = new Creature({ sprite: creature.sprite, element: s.element, color: s.element_color, size: 224, label: creature.name });
  const applied = h("div", { class: "row" });
  const leftover = h("div", { class: "row" });
  const spec = () => ({
    reset: true, clear_paint: true, description: look.description,
    ...look.colors, eyes: look.eyes,
    add: Object.keys(look.acc).filter((a) => look.acc[a] === true),
    remove: Object.keys(look.acc).filter((a) => look.acc[a] === false),
    paint: look.paint,
  });

  const showResult = (res) => {
    latest = res;
    stage.setSprite(res.sprite);
    fill(applied, h("span", { class: "label" }, "Applied:"),
      res.applied.length ? res.applied.map((a) => h("span", { class: "tag tag-ok" }, a)) : h("span", { class: "dim" }, "nothing yet"));
    if (resumed) {
      resumed = false;
      if (res.leftover) { auto.details = res.leftover; auto.keys = Object.keys(look.paint); }
    }
    if (painterName && (res.leftover || "") !== auto.details && !auto.busy) {
      clearTimeout(auto.timer);
      if (!res.leftover) { dropAutoPaint(); preview(); }
      else auto.timer = setTimeout(() => autoPaint(res.leftover), 1200); // wait until typing pauses
    }
    drawLeftover();
    syncChips();
    editor.setBase(decodeSprite(res.base)[0]);
  };

  function drawLeftover() {
    clear(leftover);
    const left = latest && latest.leftover;
    if (!left) return;
    if (!painterName) {
      leftover.append(h("span", { class: "label" }, "Not covered:"), h("span", { class: "tag tag-todo" }, left),
        h("span", { class: "dim" }, "paint it below! Automatic painting needs the Claude Code or Codex CLI, and none was found " +
          "(run `promptlings doctor` to see why)."));
    } else if (auto.busy || auto.timer && left !== auto.details) {
      leftover.append(h("span", { class: "label" }, "Painting:"), h("span", { class: "tag tag-todo" }, left),
        h("span", { class: "painting-dot", "aria-hidden": "true" }), h("span", { class: "dim" }, `${painterName} is painting it…`));
    } else if (auto.error && left === auto.details) {
      leftover.append(h("span", { class: "label" }, "Not painted:"), h("span", { class: "tag tag-todo" }, left),
        h("span", { class: "dim" }, auto.error), repaintButton("Try again"));
    } else if (left === auto.details) {
      leftover.append(h("span", { class: "label" }, "Painted:"), h("span", { class: "tag tag-ok" }, left), repaintButton("Repaint"));
    } else {
      leftover.append(h("span", { class: "label" }, "Not painted yet:"), h("span", { class: "tag tag-todo" }, left),
        repaintButton(`✨ Paint it with ${painterName}`));
    }
  }

  function repaintButton(label) {
    return h("button", { class: "btn btn-ghost btn-small", onclick: () => autoPaint(latest.leftover) }, label);
  }

  function dropAutoPaint() {
    for (const k of auto.keys) delete look.paint[k];
    auto.keys = [];
    auto.details = "";
    auto.error = "";
  }

  async function autoPaint(details) {
    clearTimeout(auto.timer);
    auto.timer = null;
    const seq = ++auto.seq;
    auto.busy = true;
    drawLeftover();
    try {
      const res = await post("/api/paint", { ...spec(), details });
      if (seq !== auto.seq) return;
      dropAutoPaint(); // replace the previous automatic pixels, keep hand-painted ones
      Object.assign(look.paint, res.paint);
      auto.keys = Object.keys(res.paint);
      auto.details = details;
      toast(`${painterName} painted “${details}”.`, "good");
    } catch (e) {
      if (seq !== auto.seq) return;
      auto.details = details;
      auto.error = e.message;
    } finally {
      if (seq === auto.seq) auto.busy = false;
    }
    preview();
  }

  const preview = debounce(async () => {
    try { showResult(await post("/api/preview", spec())); } catch (e) { toast(e.message, "bad"); }
  }, 220);

  // description
  const desc = h("textarea", { class: "textarea", id: "pl-desc", maxlength: String(opts.max_description),
    placeholder: "e.g. lavender with a red lightning scar, sleepy eyes and a tiny top hat" });
  desc.value = look.description;
  const counter = h("div", { class: "counter" });
  const onDesc = () => {
    look.description = desc.value;
    counter.textContent = `${desc.value.length}/${opts.max_description}`;
    preview();
  };
  desc.addEventListener("input", onDesc);
  counter.textContent = `${desc.value.length}/${opts.max_description}`;

  // color chips
  let slot = "primary";
  const slotSeg = h("div", { class: "seg", role: "group", "aria-label": "Body part" });
  const swatches = h("div", { class: "chips" });
  const renderSlots = () => {
    fill(slotSeg, Object.entries(SLOT_LABEL).map(([k, label]) =>
      h("button", { "aria-pressed": String(k === slot), onclick: () => { slot = k; renderSlots(); syncChips(); } }, label)));
  };
  const colorChip = (name, hex) => h("button", { class: "chip", dataset: { color: hex }, onclick: () => {
    look.colors[slot] = look.colors[slot] === hex ? undefined : hex;
    if (!look.colors[slot]) delete look.colors[slot];
    preview(); syncChips();
  } }, h("span", { class: "swatch", style: { background: hex } }), name);
  const custom = h("input", { type: "color", class: "color-input", "aria-label": "Custom color", value: "#8e5cd9",
                              oninput: () => { look.colors[slot] = custom.value; preview(); syncChips(); } });
  append(swatches, [
    h("button", { class: "chip", dataset: { color: "auto" }, onclick: () => { delete look.colors[slot]; preview(); syncChips(); } }, "Auto"),
    Object.entries(opts.colors).filter(([n]) => n !== "grey").map(([n, hex]) => colorChip(n, hex)), custom]);

  // eyes + accessories
  const eyeChips = h("div", { class: "chips" },
    h("button", { class: "chip", dataset: { eyes: "" }, onclick: () => { look.eyes = null; preview(); syncChips(); } }, "Auto"),
    opts.eyes.map((e) => h("button", { class: "chip", dataset: { eyes: e }, onclick: () => { look.eyes = e; preview(); syncChips(); } }, cap(e))));
  const bySlot = {};
  for (const [acc, where] of Object.entries(opts.accessories)) (bySlot[where] = bySlot[where] || []).push(acc);
  const accChips = h("div", { class: "chip-group" }, Object.entries(bySlot).map(([where, list]) =>
    h("div", { class: "chips", role: "group", "aria-label": SLOT_TITLE[where] || where },
      h("span", { class: "label", style: { alignSelf: "center", minWidth: "3.2rem" } }, SLOT_TITLE[where] || where),
      list.map((acc) => h("button", { class: "chip", dataset: { acc }, onclick: () => toggleAcc(acc, where) }, acc.replace("_", " "))))));
  const wearing = (acc) => latest && latest.appearance.accessories.includes(acc);
  const toggleAcc = (acc, where) => {
    if (wearing(acc)) look.acc[acc] = false;
    else {
      for (const other of bySlot[where]) if (look.acc[other] === true || wearing(other)) look.acc[other] = false;
      look.acc[acc] = true;
    }
    preview();
  };

  function syncChips() {
    const pal = latest ? latest.appearance.palette : creature.appearance.palette;
    const key = slot === "eyes_color" ? "eyes" : slot;
    swatches.querySelectorAll("[data-color]").forEach((b) => {
      const c = b.dataset.color;
      b.setAttribute("aria-pressed", String(c === "auto" ? !look.colors[slot] : look.colors[slot] === c));
    });
    custom.value = look.colors[slot] || pal[key] || "#8e5cd9";
    eyeChips.querySelectorAll("[data-eyes]").forEach((b) =>
      b.setAttribute("aria-pressed", String(b.dataset.eyes ? look.eyes === b.dataset.eyes : !look.eyes)));
    accChips.querySelectorAll("[data-acc]").forEach((b) => b.setAttribute("aria-pressed", String(!!wearing(b.dataset.acc))));
  }

  // paint editor
  const editor = paintEditor(look, opts, () => preview());

  const next = h("button", { class: "btn btn-primary btn-big" }, "Next: lock it in");
  next.addEventListener("click", async () => {
    if (auto.busy || auto.timer) return toast(`${painterName} is still painting. One moment!`);
    try {
      await busy(next, post("/api/customize", spec()));
      await ctx.refresh();
      go("seal");
    } catch (e) { toast(e.message, "bad"); }
  });

  // derive which settings are explicit (not from the description) once, then preview
  (async () => {
    try {
      const base = await post("/api/preview", { reset: true, clear_paint: true, description: look.description, paint: look.paint });
      const cur = creature.appearance;
      for (const [k, key] of [["primary", "primary"], ["secondary", "secondary"], ["accent", "accent"], ["eyes_color", "eyes"]]) {
        if (cur.palette[key] !== base.appearance.palette[key]) look.colors[k] = cur.palette[key];
      }
      if (cur.eyes !== base.appearance.eyes) look.eyes = cur.eyes;
      for (const a of cur.accessories) if (!base.appearance.accessories.includes(a)) look.acc[a] = true;
      for (const a of base.appearance.accessories) if (!cur.accessories.includes(a)) look.acc[a] = false;
      showResult(await post("/api/preview", spec()));
    } catch (e) { toast(e.message, "bad"); }
  })();
  renderSlots();

  return h("div", {},
    title("Make it yours", painterName
      ? `Describe ${creature.name} in your own words: ${painterName} paints details like scars or freckles for you. Or tap chips and paint by hand.`
      : `Describe ${creature.name} in your own words, tap a few chips, or paint pixels by hand.`),
    h("div", { class: "look-grid" },
      h("div", { class: "look-preview panel" },
        stage.root,
        h("div", { class: "name" }, creature.name),
        h("div", { class: "hero-tags" }, elementBadge(s.element, s.element_color), h("span", { class: "badge" }, s.name)),
        h("div", { class: "interp", "aria-live": "polite" }, applied, leftover)),
      h("div", { class: "look-controls" },
        h("div", { class: "panel field" },
          h("label", { class: "label", for: "pl-desc" }, "Describe its look"), desc, counter),
        h("div", { class: "panel chip-group" },
          h("div", { class: "panel-head", style: { marginBottom: ".2rem" } }, h("h3", { style: { margin: 0 } }, "Colors"), slotSeg),
          swatches),
        h("div", { class: "panel chip-group" }, h("h3", {}, "Eyes"), eyeChips),
        h("div", { class: "panel chip-group" }, h("h3", {}, "Accessories"), accChips),
        h("details", { class: "box", open: Object.keys(look.paint).length > 0 || window.innerWidth > 760 },
          h("summary", {}, icon("battles"), "Pixel paint editor"),
          h("div", { class: "box-body" }, editor.el)))),
    h("div", { class: "cta-bar" },
      h("button", { class: "btn btn-ghost", onclick: () => go("name") }, "Back"),
      h("span", { class: "hint" }, "You can keep changing everything until you lock it in."),
      next));
}

// ---- pixel paint editor -------------------------------------------------------------------------

function paintEditor(look, opts, onChange) {
  const N = opts.canvas;
  const canvas = h("canvas", { class: "paint-canvas", width: N * ZOOM, height: N * ZOOM, tabindex: "0",
    role: "application", "aria-label": "Paint canvas, 32 by 32 pixels. Arrow keys move, Space paints." });
  const g = canvas.getContext("2d");
  let base = null;
  let tool = "brush";
  let color = "#e04848";
  let cursor = { x: 16, y: 16 };
  let showCursor = false;
  const undo = [], redo = [];
  const counter = h("span", { class: "paint-count" });
  const palette = h("div", { class: "palette", role: "group", "aria-label": "Palette" });
  const picker = h("input", { type: "color", class: "color-input", value: color, "aria-label": "Paint color",
                              oninput: () => setColor(picker.value) });

  const snapshot = () => JSON.stringify(look.paint);
  const commit = (before) => {
    if (before !== snapshot()) {
      undo.push(before);
      redo.length = 0;
      onChange();
    }
    draw();
  };

  function setColor(c) {
    color = c.toLowerCase();
    picker.value = color;
    palette.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.c === color)));
    if (tool !== "brush") setTool("brush");
  }

  function display() {
    const grid = base ? base.map((r) => r.slice()) : Array.from({ length: N }, () => Array(N).fill(null));
    for (const [k, v] of Object.entries(look.paint)) {
      const [x, y] = k.split(",").map(Number);
      if (grid[y] && x < N) grid[y][x] = v;
    }
    return grid;
  }

  function draw() {
    const grid = display();
    g.clearRect(0, 0, canvas.width, canvas.height);
    drawGrid(g, grid, ZOOM);
    g.fillStyle = "rgba(128,128,160,.18)";
    for (let i = 1; i < N; i++) {
      g.fillRect(i * ZOOM, 0, 1, canvas.height);
      g.fillRect(0, i * ZOOM, canvas.width, 1);
    }
    g.fillStyle = "rgba(128,128,160,.4)";
    for (let i = 8; i < N; i += 8) {
      g.fillRect(i * ZOOM, 0, 1, canvas.height);
      g.fillRect(0, i * ZOOM, canvas.width, 1);
    }
    // mark hand-painted pixels with a tiny corner dot
    for (const k of Object.keys(look.paint)) {
      const [x, y] = k.split(",").map(Number);
      g.fillStyle = look.paint[k] === null ? "rgba(255,93,108,.9)" : "rgba(245,197,24,.95)";
      g.fillRect(x * ZOOM + 1, y * ZOOM + 1, 3, 3);
    }
    if (showCursor) {
      g.strokeStyle = "#f5c518";
      g.lineWidth = 2;
      g.strokeRect(cursor.x * ZOOM + 1, cursor.y * ZOOM + 1, ZOOM - 2, ZOOM - 2);
    }
    const n = Object.keys(look.paint).length;
    counter.textContent = `${n}/${opts.max_paint} pixels`;
    counter.classList.toggle("full", n >= opts.max_paint);
  }

  function apply(x, y) {
    if (x < 0 || y < 0 || x >= N || y >= N) return;
    const key = `${x},${y}`;
    if (tool === "pick") {
      const c = display()[y][x];
      if (c) setColor(c);
      return;
    }
    if (tool === "restore") { delete look.paint[key]; return; }
    const value = tool === "erase" ? null : color;
    if (!(key in look.paint) && Object.keys(look.paint).length >= opts.max_paint) {
      counter.animate([{ transform: "scale(1.2)" }, { transform: "none" }], 300);
      return;
    }
    look.paint[key] = value;
  }

  function cellAt(e) {
    const r = canvas.getBoundingClientRect();
    return { x: Math.floor(((e.clientX - r.left) / r.width) * N), y: Math.floor(((e.clientY - r.top) / r.height) * N) };
  }

  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    canvas.setPointerCapture(e.pointerId);
    const c = cellAt(e);
    drag = { before: snapshot(), last: c };
    apply(c.x, c.y);
    draw();
  });
  canvas.addEventListener("pointermove", (e) => {
    if (!drag) return;
    const c = cellAt(e);
    // fill the gap between samples so fast strokes stay continuous
    const { x: x0, y: y0 } = drag.last;
    const steps = Math.max(Math.abs(c.x - x0), Math.abs(c.y - y0));
    for (let i = 1; i <= steps; i++) apply(Math.round(x0 + ((c.x - x0) * i) / steps), Math.round(y0 + ((c.y - y0) * i) / steps));
    drag.last = c;
    draw();
  });
  const end = () => { if (drag) { const b = drag.before; drag = null; commit(b); } };
  canvas.addEventListener("pointerup", end);
  canvas.addEventListener("pointercancel", end);
  canvas.addEventListener("focus", () => { showCursor = true; draw(); });
  canvas.addEventListener("blur", () => { showCursor = false; draw(); });
  canvas.addEventListener("keydown", (e) => {
    const moves = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
    if (moves[e.key]) {
      e.preventDefault();
      cursor = { x: Math.max(0, Math.min(N - 1, cursor.x + moves[e.key][0])), y: Math.max(0, Math.min(N - 1, cursor.y + moves[e.key][1])) };
      draw();
    } else if (e.key === " " || e.key === "Enter") {
      e.preventDefault();
      const before = snapshot();
      apply(cursor.x, cursor.y);
      commit(before);
    }
  });

  const history = (from, to) => {
    if (!from.length) return;
    to.push(snapshot());
    look.paint = JSON.parse(from.pop());
    onChange();
    draw();
  };
  const toolBtn = (key, label, ic) => h("button", { class: "btn btn-small tool", dataset: { tool: key }, title: label,
    "aria-pressed": String(tool === key), onclick: () => setTool(key) }, ic ? icon(ic) : null, label);
  function setTool(t) {
    tool = t;
    tools.querySelectorAll("[data-tool]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tool === t)));
  }
  const tools = h("div", { class: "tool-row" },
    toolBtn("brush", "Brush"), toolBtn("erase", "Erase"), toolBtn("restore", "Restore"), toolBtn("pick", "Pick"));
  const el = h("div", { class: "paint" },
    h("div", { class: "paint-canvas-wrap" }, canvas),
    h("div", { class: "paint-tools" },
      tools,
      h("div", { class: "tool-row" }, picker, h("span", { class: "dim", style: { fontSize: ".8rem" } }, "or pick from its palette:")),
      palette,
      h("div", { class: "tool-row" },
        h("button", { class: "btn btn-small", onclick: () => history(undo, redo), title: "Undo (Ctrl+Z)" }, "Undo"),
        h("button", { class: "btn btn-small", onclick: () => history(redo, undo), title: "Redo (Ctrl+Y)" }, "Redo"),
        h("button", { class: "btn btn-small btn-ghost", onclick: () => {
          const before = snapshot(); look.paint = {}; commit(before);
        } }, "Clear paint")),
      counter,
      h("p", { class: "dim", style: { margin: 0, fontSize: ".8rem" } },
        "Erase makes a pixel transparent; Restore puts the original pixel back. Yellow dots mark your paint.")));
  el.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") { e.preventDefault(); history(e.shiftKey ? redo : undo, e.shiftKey ? undo : redo); }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "y") { e.preventDefault(); history(redo, undo); }
  });

  function setBase(grid) {
    base = grid;
    const colors = [];
    for (const row of grid || []) for (const c of row) if (c && !colors.includes(c)) colors.push(c);
    for (const v of Object.values(look.paint)) if (v && !colors.includes(v)) colors.push(v);
    for (const c of ["#ffffff", "#202020", "#e04848", "#3d7be0", "#f5d02f", "#4caf50"]) if (!colors.includes(c)) colors.push(c);
    fill(palette, colors.slice(0, 40).map((c) => h("button", { dataset: { c }, style: { background: c },
      "aria-label": c, title: c, "aria-pressed": String(c === color), onclick: () => setColor(c) })));
    draw();
  }

  draw();
  return { el, setBase };
}

// ---- 4. seal ---------------------------------------------------------------------------------------

function stepSeal(ctx, wiz, go) {
  const c = ctx.store.summary.creature;
  const s = starterById(ctx, c.species);
  const lock = h("button", { class: "btn btn-primary btn-big", disabled: true }, "Lock it in");
  const check = h("input", { type: "checkbox", id: "pl-final", onchange: () => { lock.disabled = !check.checked; } });
  lock.addEventListener("click", async () => {
    const ok = await confirmDialog({ title: "Lock it in?", confirm: "Lock it in", text:
      `${c.name}'s look becomes final: colors, eyes, accessories and paint can't be changed afterwards. Only skills it unlocks will add to it.` });
    if (!ok) return;
    try {
      await busy(lock, post("/api/seal", {}));
      await ctx.refresh();
      celebrate(ctx, c, s);
    } catch (e) { toast(e.message, "bad"); }
  });
  return h("div", { class: "seal-step" },
    title("Ready to hatch?"),
    new Creature({ sprite: c.sprite, element: s.element, color: s.element_color, size: 256, label: c.name }).root,
    h("h2", { style: { fontSize: "1.4rem", margin: 0 } }, c.name),
    h("div", { class: "hero-tags", style: { justifyContent: "center" } }, elementBadge(s.element, s.element_color),
      h("span", { class: "badge" }, s.name), h("span", { class: "badge badge-gold" }, `Lv ${c.level}`)),
    h("div", { class: "warn-box" },
      h("p", { style: { marginTop: 0 } }, h("b", {}, "This is final. "),
        "Once you lock it in, its look can't be changed. That's what makes it yours. Want a different one later? You can release it and hatch a new egg (your token history is kept)."),
      h("label", { class: "check", for: "pl-final" }, check, "I'm happy with how it looks")),
    h("div", { class: "cta-bar", style: { width: "100%" } },
      h("button", { class: "btn btn-ghost", onclick: () => go("look") }, "Back to design"), lock));
}

export function celebrate(ctx, c, s) {
  const egg = h("canvas", { class: "egg sprite wobble", width: 32, height: 32, "aria-hidden": "true" });
  const eg = egg.getContext("2d");
  const drawEgg = (crack) => { eg.clearRect(0, 0, 32, 32); drawGrid(eg, eggGrid(s.element_color, crack)); };
  drawEgg(0);
  const flash = h("div", { class: "flash" });
  const confetti = h("canvas", { class: "confetti", "aria-hidden": "true" });
  const inner = h("div", { class: "celebrate-inner" }, egg, h("p", { class: "muted" }, "Something is happening…"));
  const overlay = h("div", { class: "celebrate", style: { "--el": s.element_color }, role: "dialog", "aria-modal": "true",
                             "aria-label": `${c.name} hatched` }, confetti, inner, flash);
  document.body.append(overlay);
  const t = REDUCED ? 150 : 650;
  [1, 2, 3].forEach((n) => setTimeout(() => drawEgg(n), t * n));
  setTimeout(() => {
    flash.classList.add("go");
    const done = h("button", { class: "btn btn-primary btn-big" }, "Let's go!");
    const finish = () => {
      overlay.remove();
      ctx.navigate("home");
      ctx.route();
    };
    done.addEventListener("click", finish);
    fill(inner, 
      h("div", { class: "pop" }, new Creature({ sprite: c.sprite, element: s.element, color: s.element_color, size: 240, label: c.name }).root),
      h("div", { class: "title" }, pixelText("It hatched!")),
      h("p", { style: { margin: 0, fontSize: "1.1rem" } }, `Welcome, ${c.name} the ${s.name}! It is level ${c.level}.`),
      h("p", { class: "muted", style: { margin: 0 } }, "It grows with every token you spend in Claude Code and Codex."),
      done);
    done.focus();
    runConfetti(confetti, s.element_color);
  }, t * 4);
}

function runConfetti(canvas, color) {
  if (REDUCED) return;
  const w = (canvas.width = Math.floor(window.innerWidth / 4));
  const hgt = (canvas.height = Math.floor(window.innerHeight / 4));
  const g = canvas.getContext("2d");
  const colors = [color, "#f5c518", "#ffffff", "#8f7dff", "#4cc26a", "#ff5d6c"];
  const bits = Array.from({ length: 140 }, () => ({
    x: w / 2, y: hgt / 2, vx: (Math.random() - 0.5) * 5, vy: -Math.random() * 4.5 - 1, c: colors[Math.floor(Math.random() * colors.length)],
  }));
  let frames = 0;
  const step = () => {
    if (!canvas.isConnected || frames++ > 240) return;
    g.clearRect(0, 0, w, hgt);
    for (const b of bits) {
      b.vy += 0.08; b.x += b.vx; b.y += b.vy; b.vx *= 0.99;
      g.fillStyle = b.c;
      g.fillRect(Math.round(b.x), Math.round(b.y), 1, 1);
    }
    requestAnimationFrame(step);
  };
  step();
}
