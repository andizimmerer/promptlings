// Skills: the tree as a graph with prerequisite lines, a detail panel and the loadout editor.

import { get, post } from "./api.js";
import { busy, h, progressBar, svg, toast, fill } from "./ui.js";
import { icon } from "./pixel.js";

const COLS = ["power", "endurance", "mastery"];
const COL_TITLE = { power: "Power", endurance: "Endurance", mastery: "Mastery" };

export function renderSkills(el, ctx, r) {
  el.append(h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, icon("skills"), "Skill tree"),
      h("p", {}, "Token goals on specific models earn skills. You choose which to learn. Some change how your Promptling looks."))),
    h("div", { class: "loading" }, "Loading the tree…"));
  let selected = r.arg ? decodeURIComponent(r.arg) : null;
  let tree = null;

  const load = async () => {
    try {
      tree = await get("/api/tree");
    } catch (e) {
      toast(e.message, "bad");
      return;
    }
    draw();
  };

  function draw() {
    const nodes = tree.nodes;
    if (!selected || !nodes.some((n) => n.id === selected)) {
      const ready = nodes.find((n) => n.ready);
      const next = ctx.store.summary.creature && ctx.store.summary.creature.next_unlock;
      selected = ready ? ready.id : next ? next.id : nodes[0].id;
    }
    const readyCount = nodes.filter((n) => n.ready).length;
    const graph = treeGraph(nodes, selected, (id) => { selected = id; draw(); });
    const loadout = loadoutEditor(tree, ctx, async () => { await load(); });
    fill(el, 
      h("div", { class: "page-head" },
        h("div", {}, h("h1", {}, icon("skills"), "Skill tree"),
          h("p", {}, "Token goals on specific models earn skills. You choose which to learn. Some change how your Promptling looks.")),
        h("div", { class: "tool-row" },
          readyCount ? h("span", { class: "badge badge-good" }, `✨ ${readyCount} ready to learn`) : null,
          h("span", { class: "badge badge-gold" }, `${nodes.filter((n) => n.unlocked).length}/${nodes.length} learned`))),
      h("div", { class: "skills-layout" },
        h("section", { class: "panel tree", "aria-label": "Skill tree" }, graph),
        h("div", { class: "detail" }, nodeDetail(nodes.find((n) => n.id === selected), nodes, tree, ctx, load), loadout)));
    requestAnimationFrame(() => drawLines(graph, nodes));
  }

  el.refresh = () => { if (tree) load(); };
  load();
}

function place(n) {
  if (n.branch === "start") return { row: 2, col: n.kind === "attack" && n.element === "neutral" ? 1 : 2 };
  if (n.branch === "capstone") return { row: 6, col: 2 };
  if (n.branch === "secret") return { row: 6, col: 3 };
  return { row: 2 + n.tier, col: COLS.indexOf(n.branch) + 1 };
}

function nodeState(n) {
  if (n.unlocked) return "unlocked";
  if (n.ready) return "learnable";
  if (n.prereqs_met) return "ready";
  return "locked";
}

function treeGraph(nodes, selected, onSelect) {
  const grid = h("div", { class: "tree-grid", role: "list" },
    COLS.map((c, i) => h("div", { class: "tree-col-head", style: { gridRow: 1, gridColumn: i + 1 } }, COL_TITLE[c])));
  for (const n of nodes) {
    const { row, col } = place(n);
    const st = nodeState(n);
    const btn = h("button", {
      class: `node ${st === "unlocked" || st === "learnable" ? "" : "locked"} ${st === "ready" ? "ready" : ""} ${st === "learnable" ? "learnable" : ""} ${n.secret ? "secret" : ""} ${n.branch === "capstone" ? "capstone" : ""}`,
      style: { "--el": n.element_color, gridRow: row, gridColumn: col },
      dataset: { id: n.id }, role: "listitem", "aria-pressed": String(n.id === selected),
      "aria-label": `${n.name}, ${n.unlocked ? "learned" : n.ready ? "ready to learn" : `locked, ${n.pct}%`}`,
      onclick: () => onSelect(n.id),
    },
      h("span", { class: "node-gem" }, icon(n.hidden ? "glitch" : n.unlocked || st === "ready" ? n.element : "egg")),
      h("span", { class: "node-name" }, n.name),
      h("span", { class: "node-sub" }, n.branch === "start" ? "Starter" : n.branch === "capstone" ? "Capstone" : n.secret ? "Secret" : `Tier ${n.tier}`),
      n.unlocked || n.ready ? null : progressBar(n.pct, n.element_color, `${n.pct}%`),
      n.in_loadout ? h("span", { class: "equipped" }, "ACTIVE") : null,
      n.ready ? h("span", { class: "learn-flag" }, "LEARN!") : null);
    grid.append(btn);
  }
  grid.append(h("div", { class: "tree-col-head", style: { gridRow: 6, gridColumn: 1, alignSelf: "center" } }, "Ultimate"));
  const wrap = h("div", { style: { position: "relative" } }, svg("svg", { class: "tree-lines", "aria-hidden": "true" }), grid);
  if (window.ResizeObserver) new ResizeObserver(() => drawLines(wrap, nodes)).observe(grid);
  return wrap;
}

function drawLines(wrap, nodes) {
  const lines = wrap.querySelector(".tree-lines");
  if (!lines || !wrap.isConnected) return;
  while (lines.firstChild) lines.firstChild.remove();
  const box = wrap.getBoundingClientRect();
  const pos = {};
  wrap.querySelectorAll(".node").forEach((b) => {
    const r = b.getBoundingClientRect();
    pos[b.dataset.id] = { x: r.left - box.left + r.width / 2, top: r.top - box.top, bottom: r.bottom - box.top };
  });
  for (const n of nodes) {
    for (const p of n.prereqs) {
      const a = pos[p], b = pos[n.id];
      if (!a || !b) continue;
      const midY = (a.bottom + b.top) / 2;
      const d = `M${a.x},${a.bottom} C${a.x},${midY} ${b.x},${midY} ${b.x},${b.top}`;
      const on = nodes.find((x) => x.id === p).unlocked;
      lines.append(svg("path", { d, class: on && n.unlocked ? "on" : "" }));
    }
  }
}

function nodeDetail(n, nodes, tree, ctx, reload) {
  const state = nodeState(n);
  const facts = n.kind === "passive" || n.hidden ? null : h("div", { class: "facts" },
    h("div", {}, h("b", {}, n.power ? String(n.power) : "-"), h("span", {}, "power")),
    h("div", {}, h("b", {}, `${n.accuracy}%`), h("span", {}, "accuracy")),
    h("div", {}, h("b", {}, n.kind_label), h("span", {}, "kind")));
  const reqs = n.unlocked ? h("p", { class: "badge badge-good", style: { justifySelf: "start", margin: 0 } }, "Learned")
    : n.ready ? h("p", { class: "muted", style: { margin: 0 } }, "Earned! Your tokens hit the goal. Learn it whenever you like.")
    : h("div", { style: { display: "grid", gap: ".5rem" } },
        h("h3", { style: { margin: 0 } }, "How to unlock"),
        !n.prereqs_met && n.prereq_names.length ? h("p", { class: "muted", style: { margin: 0 } }, `First learn ${n.prereq_names.join(" and ")}.`) : null,
        n.hidden ? h("p", { class: "muted", style: { margin: 0 } }, "Keep prompting. Secrets reveal themselves.") : null,
        n.requirements.map((alt, i) => [
          i ? h("div", { class: "alt-or" }, "— OR —") : null,
          h("div", { class: "alt" }, alt.map((c) => h("div", { class: "cond" },
            h("div", { class: "cond-head" }, h("span", {}, c.text), h("b", {}, `${c.pct}%`)),
            progressBar(c.pct, n.element_color, c.text)))),
        ]));
  let action = null;
  if (n.ready) {
    action = h("button", { class: "btn btn-primary learn-btn" }, `✨ Learn ${n.name}`);
    action.addEventListener("click", async () => {
      try {
        await busy(action, post("/api/learn", { id: n.id }));
        toast(`${n.name} learned!${n.mutation ? ` Look: + ${n.mutation.replace(/_/g, " ")}` : ""}`, "good");
        await ctx.refresh();
        reload();
      } catch (e) { toast(e.message, "bad"); }
    });
  } else if (n.unlocked && n.active) {
    const inLoadout = tree.loadout.includes(n.id);
    action = h("button", { class: `btn ${inLoadout ? "btn-ghost" : "btn-primary"}` }, inLoadout ? "Remove from loadout" : "Add to loadout");
    action.addEventListener("click", async () => {
      const ids = inLoadout ? tree.loadout.filter((x) => x !== n.id) : [...tree.loadout, n.id];
      if (ids.length > tree.max_loadout) return toast(`A loadout holds ${tree.max_loadout} skills. Remove one first.`, "bad");
      try {
        await busy(action, post("/api/loadout", { ids }));
        toast(inLoadout ? `${n.name} benched.` : `${n.name} is ready for battle!`, "good");
        await ctx.refresh();
        reload();
      } catch (e) { toast(e.message, "bad"); }
    });
  }
  return h("section", { class: "panel", style: { display: "grid", gap: ".9rem" }, "aria-live": "polite" },
    h("div", { class: "detail-head" },
      h("span", { class: "node-gem", style: { "--el": n.element_color, background: state === "unlocked" || state === "learnable" ? n.element_color : "var(--panel-3)" } },
        icon(n.hidden ? "glitch" : n.element)),
      h("div", {}, h("h2", {}, n.name),
        h("div", { class: "hero-tags" },
          h("span", { class: "badge badge-el", style: { "--el": n.element_color } }, n.hidden ? "???" : n.element),
          h("span", { class: "badge" }, n.branch === "start" ? "starter" : n.secret ? "secret" : n.branch === "capstone" ? "capstone" : `tier ${n.tier}`),
          n.mutation ? h("span", { class: "badge badge-gold" }, `+ ${n.mutation.replace(/_/g, " ")}`) : null))),
    n.flavor ? h("p", { class: "flavor" }, n.flavor) : null,
    facts,
    n.effects.length ? h("div", { class: "chips" }, n.effects.map((e) => h("span", { class: "tag" }, e))) : null,
    reqs, action);
}

function loadoutEditor(tree, ctx, reload) {
  const actives = tree.nodes.filter((n) => n.unlocked && n.active);
  let ids = tree.loadout.slice();
  const slots = h("div", { class: "slots" });
  const list = h("div", { class: "picklist" });
  const save = h("button", { class: "btn btn-primary btn-small", disabled: true }, "Save loadout");
  const auto = h("button", { class: "btn btn-ghost btn-small" }, "Auto-pick");
  const byId = Object.fromEntries(actives.map((n) => [n.id, n]));
  const dirty = () => ids.join() !== tree.loadout.join();
  const draw = () => {
    fill(slots, [0, 1, 2, 3].slice(0, tree.max_loadout).map((i) => {
      const n = byId[ids[i]];
      return n
        ? h("button", { class: "slot filled", style: { "--el": n.element_color }, title: "Remove", "aria-label": `Remove ${n.name}`,
                        onclick: () => { ids.splice(i, 1); draw(); } },
            h("span", { class: "node-gem", style: { background: n.element_color } }, icon(n.element)), n.name)
        : h("div", { class: "slot" }, "empty");
    }));
    fill(list, actives.map((n) => h("button", { class: "pick", "aria-pressed": String(ids.includes(n.id)), onclick: () => {
      if (ids.includes(n.id)) ids = ids.filter((x) => x !== n.id);
      else if (ids.length < tree.max_loadout) ids.push(n.id);
      else return toast(`Only ${tree.max_loadout} skills fit. Tap a slot to free one.`);
      draw();
    } }, h("span", { class: "node-gem", style: { background: n.element_color } }, icon(n.element)), n.name,
      h("small", {}, n.power ? `PW ${n.power}` : n.kind_label))));
    save.disabled = !dirty() || ids.length === 0;
  };
  const submit = async (body, button) => {
    try {
      await busy(button, post("/api/loadout", body));
      toast("Loadout saved.", "good");
      await ctx.refresh();
      reload();
    } catch (e) { toast(e.message, "bad"); }
  };
  save.addEventListener("click", () => submit({ ids }, save));
  auto.addEventListener("click", () => submit({ ids: [] }, auto));
  draw();
  return h("section", { class: "panel", style: { display: "grid", gap: ".8rem" } },
    h("div", { class: "panel-head", style: { margin: 0 } }, h("h2", {}, "Battle loadout"), h("div", { class: "tool-row" }, auto, save)),
    h("p", { class: "dim", style: { margin: 0, fontSize: ".82rem" } }, `Up to ${tree.max_loadout} active skills. Passives always apply.`),
    slots, list);
}
