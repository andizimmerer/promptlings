// Arena: setup, coworker cards with challenges, inbox, outgoing and history.

import { get, post } from "./api.js";
import { busy, h, timeAgo, toast, fill } from "./ui.js";
import { Creature, elementBadge, icon, spriteCanvas } from "./pixel.js";

export function renderArena(el, ctx) {
  el.append(h("div", { class: "loading" }, "Entering the arena…"));
  const load = async () => {
    let data;
    try { data = await get("/api/arena"); } catch (e) { toast(e.message, "bad"); return; }
    fill(el, data.configured ? arenaView(data, ctx, load) : setupView(data, ctx, load));
  };
  el.refresh = () => { if (!el.querySelector("input:focus, textarea:focus")) load(); };
  load();
}

function head(extra) {
  return h("div", { class: "page-head" },
    h("div", {}, h("h1", {}, icon("arena"), "Arena"),
      h("p", {}, "Battle your coworkers' Promptlings. You only see fuzzy cards, so every fight is a gamble.")),
    extra);
}

// ---- setup ---------------------------------------------------------------------------

function setupView(data, ctx, reload) {
  let kind = "git";
  const where = h("input", { class: "input", id: "ar-where", required: true, autocomplete: "off",
                             placeholder: "git@github.com:yourco/promptlings-arena.git" });
  const handle = h("input", { class: "input", id: "ar-handle", value: data.default_handle, pattern: "[a-z0-9_-]{2,32}",
                              required: true, autocomplete: "off", spellcheck: "false" });
  const whereLabel = h("label", { class: "label", for: "ar-where" }, "Private team repo URL");
  const pick = (k) => {
    kind = k;
    whereLabel.textContent = k === "git" ? "Private team repo URL" : "Shared folder path";
    where.placeholder = k === "git" ? "git@github.com:yourco/promptlings-arena.git" : "/mnt/team-share/promptlings-arena";
  };
  const radio = (k, title, sub) => h("label", { class: "radio-card" },
    h("input", { type: "radio", name: "ar-kind", value: k, checked: k === kind, onchange: () => pick(k) }),
    h("span", {}, h("b", {}, title), h("small", {}, sub)));
  const submit = h("button", { class: "btn btn-primary btn-big", type: "submit" }, "Join the arena");
  const form = h("form", { class: "panel setup", onsubmit: async (e) => {
    e.preventDefault();
    const body = { handle: handle.value.trim(), [kind === "git" ? "git" : "dir"]: where.value.trim() };
    try {
      await busy(submit, post("/api/arena/setup", body));
      toast("You're in! Syncing your card…", "good");
      try { await post("/api/arena/sync", {}); } catch (_) { /* first sync can wait */ }
      await ctx.refresh();
      reload();
    } catch (err) { toast(err.message, "bad"); }
  } },
    h("h2", {}, "Join your team's arena"),
    h("p", { class: "muted", style: { margin: 0 } },
      "The arena is a meeting point your team already controls: an empty private git repo or a shared folder. Nothing is published to the internet, and access is whatever your git host or file share allows."),
    h("div", { class: "radio-row" },
      radio("git", "Private git repo", "GitHub, GitLab, Bitbucket… uses your normal git credentials"),
      radio("dir", "Shared folder", "a network drive or synced team folder")),
    h("div", { class: "field" }, whereLabel, where),
    h("div", { class: "field" }, h("label", { class: "label", for: "ar-handle" }, "Your handle"), handle,
      h("span", { class: "dim", style: { fontSize: ".8rem" } }, "2-32 characters: a-z, 0-9, _ or -. Coworkers challenge you by this name.")),
    h("div", {}, submit));
  return h("div", {}, head(null), form);
}

// ---- configured ----------------------------------------------------------------------------

function arenaView(data, ctx, reload) {
  const sync = h("button", { class: "btn" }, "Sync now");
  sync.addEventListener("click", async () => {
    try {
      const res = await busy(sync, post("/api/arena/sync", {}));
      if (res.news.length) res.news.forEach((n) => toast(n, "gold", 7000));
      else toast("Synced. No new results.");
      await ctx.refresh();
      reload();
    } catch (e) { toast(e.message, "bad"); }
  });
  const wild = h("button", { class: "btn btn-primary" }, icon("swords"), "Wild battle");
  wild.addEventListener("click", async () => {
    try {
      const res = await busy(wild, post("/api/wild", {}));
      ctx.navigate(`battles/${res.id}`);
    } catch (e) { toast(e.message, "bad"); }
  });
  const others = data.trainers.filter((t) => !t.me);
  const me = data.trainers.find((t) => t.me);
  const openWith = new Set(data.outgoing.map((o) => o.to).concat(data.incoming.map((i) => i.from)));
  return h("div", {},
    head(h("div", { class: "tool-row" }, sync, wild)),
    h("div", { class: "arena-meta", style: { marginBottom: "1rem" } },
      h("span", { class: "badge badge-gold" }, `@${data.handle}`),
      h("span", {}, data.transport === "git" ? "git repo" : "shared folder"), h("code", {}, data.location),
      data.last_sync ? h("span", {}, `· synced ${timeAgo(data.last_sync)}`) : null,
      h("span", {}, `· auto-sync every ${Math.round(data.sync_interval / 60)} min`)),
    h("div", { class: "arena-grid" },
      h("section", { class: "panel" }, h("h2", {}, `Incoming (${data.incoming.length})`), inbox(data, ctx, reload)),
      h("section", { class: "panel" }, h("h2", {}, "Your challenges"), outgoing(data)),
      h("section", { class: "panel span-2" },
        h("div", { class: "panel-head" }, h("h2", {}, `Trainers (${others.length})`),
          h("span", { class: "dim", style: { fontSize: ".8rem" } }, "Power is a ±20% rumor. Mutations hint at unlocked skills.")),
        others.length || me
          ? h("div", { class: "trainers" }, [me, ...others].filter(Boolean).map((t) => trainerCard(t, ctx, reload, openWith.has(t.handle))))
          : h("div", { class: "empty" }, "Nobody here yet. Share the arena with your team and press Sync.")),
      h("section", { class: "panel span-2" }, h("h2", {}, "History"), history(data, ctx))));
}

function trainerCard(t, ctx, reload, busyWith) {
  const card = h("article", { class: "tcard", style: { "--el": t.element_color }, "aria-label": `${t.handle}'s ${t.name}` },
    t.me ? h("span", { class: "badge badge-gold you" }, "You") : null,
    h("div", { class: "tcard-art" }, new Creature({ sprite: t.sprite, element: t.element, color: t.element_color, size: 84, particles: false }).root),
    h("div", { class: "tcard-head" }, h("b", {}, t.name), h("span", {}, `@${t.handle}`)),
    h("div", { class: "hero-tags" }, elementBadge(t.element || "neutral", t.element_color), h("span", { class: "badge" }, t.species_name)),
    h("div", { class: "facts" },
      h("div", {}, h("b", {}, t.level_band), "level"),
      h("div", {}, h("b", {}, `${t.wins}-${t.losses}`), "W-L"),
      h("div", {}, h("b", {}, t.power), "power")),
    h("div", { class: "muts" }, t.mutations !== "-" ? `Mutations: ${t.mutations}` : "No visible mutations"));
  if (!t.me) {
    const btn = h("button", { class: "btn btn-small btn-primary", disabled: busyWith }, busyWith ? "Challenge open" : "Challenge");
    const slot = h("div", {}, btn);
    btn.addEventListener("click", () => {
      const msg = h("input", { class: "input", maxlength: "200", placeholder: "Trash talk (optional)", "aria-label": "Trash talk" });
      const send = h("button", { class: "btn btn-small btn-danger", type: "submit" }, "Send challenge");
      const form = h("form", { class: "challenge-form", onsubmit: async (e) => {
        e.preventDefault();
        try {
          await busy(send, post("/api/challenge", { handle: t.handle, message: msg.value }));
          toast(`Challenge sent to ${t.handle}. Your creature is sealed until they answer.`, "good");
          await ctx.refresh();
          reload();
        } catch (err) { toast(err.message, "bad"); }
      } }, msg, h("div", { class: "tool-row" }, send,
        h("button", { class: "btn btn-small btn-ghost", type: "button", onclick: () => fill(slot, btn) }, "Cancel")));
      fill(slot, form);
      msg.focus();
    });
    card.append(slot);
  }
  return card;
}

function inbox(data, ctx, reload) {
  if (!data.incoming.length) return h("p", { class: "muted", style: { margin: 0 } }, "No challenges waiting. Feeling brave? Challenge someone below.");
  return h("div", { class: "inbox" }, data.incoming.map((ch) => {
    const accept = h("button", { class: "btn btn-small btn-good" }, "Accept");
    const decline = h("button", { class: "btn btn-small btn-ghost" }, "Decline");
    const act = async (button, action) => {
      try {
        await busy(button, post(`/api/${action}`, { id: ch.id }));
        toast(action === "accept" ? "Accepted! The battle resolves when they sync." : "Declined.", action === "accept" ? "good" : "info");
        await ctx.refresh();
        reload();
      } catch (e) { toast(e.message, "bad"); }
    };
    accept.addEventListener("click", () => act(accept, "accept"));
    decline.addEventListener("click", () => act(decline, "decline"));
    const c = ch.card;
    return h("div", { class: "inc" },
      spriteCanvas(c.sprite),
      h("div", { class: "text" },
        h("b", {}, `@${ch.from}`), ` sends ${c.name} (${c.species_name}, lv ${c.level_band}, power ${c.power})`,
        ch.message ? h("div", { class: "quote" }, `“${ch.message}”`) : null,
        h("div", { class: "dim", style: { fontSize: ".75rem" } }, timeAgo(ch.created))),
      h("div", { class: "actions" }, accept, decline));
  }));
}

function outgoing(data) {
  if (!data.outgoing.length) return h("p", { class: "muted", style: { margin: 0 } }, "No open challenges.");
  return h("div", { class: "inbox" }, data.outgoing.map((o) =>
    h("div", { class: "out" }, h("span", {}, "vs ", h("b", {}, `@${o.to}`)), h("span", { class: "badge" }, o.label))));
}

function history(data, ctx) {
  if (!data.history.length) return h("p", { class: "muted", style: { margin: 0 } }, "No challenges yet.");
  return h("div", { class: "table-scroll" }, h("table", { class: "table" },
    h("thead", {}, h("tr", {}, h("th", {}, "When"), h("th", {}, "Opponent"), h("th", {}, "Role"), h("th", {}, "Status"), h("th", {}, "Result"), h("th", {}, ""))),
    h("tbody", {}, data.history.map((r) => h("tr", {},
      h("td", { class: "dim" }, timeAgo(r.created)),
      h("td", {}, h("b", {}, `@${r.opponent}`)),
      h("td", {}, r.role),
      h("td", {}, r.label),
      h("td", {}, r.result ? h("span", { class: `badge ${r.result === "won" ? "badge-good" : "badge-bad"}` }, r.result) : "-"),
      h("td", {}, r.replay ? h("button", { class: "btn btn-small", onclick: () => ctx.navigate(`battles/${r.id}`) }, "Replay") : null))))));
}
