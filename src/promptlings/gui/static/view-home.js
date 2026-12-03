// Home: the creature on its stage, level ring, stats, record, next unlock and news.

import { post } from "./api.js";
import { busy, fmtTokens, h, progressBar, statBar, svg, timeAgo, toast, fill } from "./ui.js";
import { Creature, elementBadge, icon, pixelText } from "./pixel.js";

export function renderHome(el, ctx) {
  let stage = null;
  let shown = null;
  const draw = () => {
    const c = ctx.store.summary.creature;
    const key = JSON.stringify([c, ctx.store.summary.news]);
    if (!c || key === shown) return; // polling: only rebuild when something changed
    shown = key;
    if (!stage) stage = new Creature({ sprite: c.sprite, element: c.element, color: c.element_color, size: 232, label: `${c.name} the ${c.species_name}` });
    else stage.setSprite(c.sprite);
    fill(el, 
      h("div", { class: "home-grid" },
        hero(c, stage),
        h("div", { class: "home-side" }, upgrades(c), nextUnlock(c), record(c, ctx), news(ctx.store.summary.news))));
  };
  el.refresh = draw;
  draw();
}

function levelRing(c) {
  const start = c.xp_level_start, end = c.xp_next;
  const pct = end ? Math.max(0, Math.min(1, (c.xp - start) / Math.max(1, end - start))) : 1;
  const r = 40, len = 2 * Math.PI * r;
  return h("div", { class: "ring", role: "img", "aria-label": `Level ${c.level}, ${Math.round(pct * 100)}% to next level` },
    svg("svg", { viewBox: "0 0 92 92" },
      svg("circle", { cx: 46, cy: 46, r, class: "track", fill: "none", "stroke-width": 8 }),
      svg("circle", { cx: 46, cy: 46, r, class: "fill", fill: "none", "stroke-width": 8, "stroke-linecap": "butt",
                      "stroke-dasharray": len.toFixed(1), "stroke-dashoffset": (len * (1 - pct)).toFixed(1) })),
    h("div", { class: "center" }, h("div", {}, h("small", {}, "LEVEL"), pixelText(String(c.level), { cls: "pixel-text" }))));
}

function hero(c, stage) {
  const toNext = c.xp_next ? c.xp_next - c.xp : 0;
  return h("section", { class: "panel hero", style: { "--el": c.element_color }, "aria-label": "Your Promptling" },
    h("div", { class: "hero-top" },
      stage.root,
      h("div", { class: "hero-info" },
        h("div", { class: "hero-tags" }, elementBadge(c.element, c.element_color), h("span", { class: "badge" }, c.species_name),
          h("span", { class: "badge", style: { color: c.rarity_color } }, c.rarity)),
        h("h1", { class: "hero-name" }, c.name),
        h("div", { class: "muted", style: { fontSize: ".9rem" } }, c.blurb),
        h("div", { class: "level-row" }, levelRing(c),
          h("div", { class: "xp-text" },
            h("div", {}, h("b", {}, fmtTokens(c.xp)), " XP"),
            c.xp_next ? h("div", {}, h("b", {}, fmtTokens(toNext)), ` to Lv ${c.level + 1}`) : h("div", {}, "Max level!"),
            h("div", { class: "dim", style: { fontSize: ".75rem" } }, `counting since ${c.counting_since}`))))),
    h("div", { class: "hero-bottom" },
      h("div", {}, h("h3", {}, "Battle stats"),
        h("div", { class: "stats" },
          statBar("HP", c.stats.hp, Math.max(400, c.stats.hp), c.element_color),
          statBar("ATK", c.stats.atk, Math.max(200, c.stats.atk), c.element_color),
          statBar("DEF", c.stats.def, Math.max(200, c.stats.def), c.element_color),
          statBar("SPD", c.stats.spd, Math.max(200, c.stats.spd), c.element_color))),
      h("div", {}, h("h3", {}, "Loadout"),
        h("div", { class: "loadout-chips" }, c.loadout_names.map((n) => h("span", { class: "badge badge-el", style: { "--el": c.element_color } }, n))),
        h("p", { class: "dim", style: { fontSize: ".8rem", margin: ".6rem 0 0" } },
          `${c.unlocked.length}/${c.skill_total} skills learned · `, h("a", { href: "#/skills" }, "open the skill tree")))));
}

function upgrades(c) {
  if (!c.ready || !c.ready.length) return null;
  const n = c.ready.length;
  return h("section", { class: "panel upgrades" },
    h("div", { class: "panel-head" }, h("h2", {}, `✨ ${n} upgrade${n > 1 ? "s" : ""} ready!`)),
    h("p", { class: "muted", style: { margin: "0 0 .7rem" } }, "Your tokens earned these. Pick what to learn:"),
    h("div", { class: "chips" }, c.ready.map((s) => h("a", { class: "badge badge-el", href: `#/skills/${encodeURIComponent(s.id)}`, style: { "--el": s.element_color } },
      icon(s.element), s.name))));
}

function nextUnlock(c) {
  const n = c.next_unlock;
  const body = n
    ? h("div", { class: "unlock" },
        h("div", { class: "unlock-name" }, icon(n.element), n.name, h("span", { class: "badge" }, `Tier ${n.tier}`),
          n.mutation ? h("span", { class: "badge badge-gold" }, `+ ${n.mutation.replace(/_/g, " ")}`) : null,
          h("b", { style: { marginLeft: "auto", fontFamily: "var(--font-pixel)" } }, `${n.pct}%`)),
        n.requirements.map((r) => h("div", { class: "req" }, h("span", {}, r.text), progressBar(r.pct, null, r.text))))
    : h("p", { class: "muted" }, "Every reachable skill is unlocked. Legendary!");
  return h("section", { class: "panel" }, h("div", { class: "panel-head" }, h("h2", {}, "Next unlock"),
    h("a", { class: "btn btn-small btn-ghost", href: "#/skills" }, "Skill tree")), body);
}

function record(c, ctx) {
  const rec = c.record || {};
  const wild = h("button", { class: "btn btn-small" }, icon("swords"), "Wild battle");
  wild.addEventListener("click", async () => {
    try {
      const res = await busy(wild, post("/api/wild", {}));
      toast(res.won ? `${c.name} won the practice battle!` : `${c.name} lost the practice battle. Next time!`, res.won ? "good" : "info");
      ctx.navigate(`battles/${res.id}`);
    } catch (e) { toast(e.message, "bad"); }
  });
  return h("section", { class: "panel" },
    h("div", { class: "panel-head" }, h("h2", {}, "Record"), wild),
    h("div", { class: "kv" },
      h("div", {}, h("b", { style: { color: "var(--good)" } }, String(rec.wins || 0)), h("span", {}, "wins")),
      h("div", {}, h("b", { style: { color: "var(--bad)" } }, String(rec.losses || 0)), h("span", {}, "losses")),
      h("div", {}, h("b", {}, (c.form >= 0 ? "+" : "") + c.form), h("span", {}, "form"))),
    h("p", { class: "dim", style: { fontSize: ".8rem", margin: ".7rem 0 0" } },
      rec.streak ? `${rec.streak} win${rec.streak > 1 ? "s" : ""} in a row. ` : "",
      "Form changes stats by 2% per point: +1 for a win, -1 for a loss in the arena."));
}

function news(items) {
  return h("section", { class: "panel" }, h("h2", {}, "News"),
    items && items.length
      ? h("ul", { class: "news" }, items.slice(0, 8).map((n) =>
          h("li", { class: `k-${n.kind}` }, h("span", {}, n.text), n.time ? h("time", {}, timeAgo(n.time)) : null)))
      : h("p", { class: "muted", style: { margin: 0 } }, "Quiet for now. New skills and arena results show up here."));
}
