// Promptlings GUI: app shell, hash router, polling and theme.

import { phoneButton } from "./phone.js";
import { ApiError, get, initToken, post } from "./api.js";
import { busy, clear, confirmDialog, h, toast, fill } from "./ui.js";
import { eggGrid, gridCanvas, icon, pixelText, spriteCanvas } from "./pixel.js";
import { renderOnboarding } from "./view-onboarding.js";
import { renderHome } from "./view-home.js";
import { renderSkills } from "./view-skills.js";
import { renderUsage } from "./view-usage.js";
import { renderArena } from "./view-arena.js";
import { renderBattles, openReplay } from "./view-battles.js";

const POLL_MS = 10000;
const VIEWS = {
  home: { label: "Home", icon: "home", render: renderHome },
  skills: { label: "Skills", icon: "skills", render: renderSkills },
  usage: { label: "Usage", icon: "usage", render: renderUsage },
  arena: { label: "Arena", icon: "arena", render: renderArena },
  battles: { label: "Battles", icon: "battles", render: renderBattles },
};

const root = document.getElementById("app");
const store = { summary: null, species: null, seenNews: new Set(), level: null };
let shell = null;
let current = null; // {name, el}
let pollTimer = null;

// ---- theme ----------------------------------------------------------------------

function storedTheme() {
  try { return localStorage.getItem("promptlings-theme"); } catch (_) { return null; }
}

function applyTheme(theme) {
  if (theme === "light" || theme === "dark") document.documentElement.dataset.theme = theme;
  else delete document.documentElement.dataset.theme;
}

function effectiveTheme() {
  const t = document.documentElement.dataset.theme;
  if (t) return t;
  return window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
}

function toggleTheme() {
  const next = effectiveTheme() === "dark" ? "light" : "dark";
  applyTheme(next);
  try { localStorage.setItem("promptlings-theme", next); } catch (_) { /* ignore */ }
  updateThemeButtons();
}

function themeButton() {
  const b = h("button", { class: "icon-btn theme-btn", onclick: toggleTheme });
  setThemeIcon(b);
  return b;
}

function setThemeIcon(b) {
  const dark = effectiveTheme() === "dark";
  fill(b, icon(dark ? "sun" : "moon"));
  b.setAttribute("aria-label", dark ? "Switch to light theme" : "Switch to dark theme");
  b.title = b.getAttribute("aria-label");
}

function updateThemeButtons() {
  document.querySelectorAll(".theme-btn").forEach(setThemeIcon);
}

// ---- routing -------------------------------------------------------------------------

function parseRoute() {
  const raw = location.hash.replace(/^#\/?/, "");
  const [path, query] = raw.split("?");
  const parts = path.split("/").filter(Boolean);
  const params = new URLSearchParams(query || "");
  return { view: parts[0] || "home", arg: parts[1] || null, params };
}

export function navigate(path) {
  if (location.hash !== "#/" + path) location.hash = "#/" + path;
  else route();
}

function needsOnboarding() {
  const c = store.summary && store.summary.creature;
  return !c || !c.sealed;
}

function route() {
  const r = parseRoute();
  const theme = r.params.get("theme");
  if (theme) applyTheme(theme);
  if (needsOnboarding() || r.view === "hatch") {
    if (needsOnboarding() || r.arg) return showOnboarding(r);
  }
  const name = VIEWS[r.view] ? r.view : "home";
  showShell();
  setActiveNav(name);
  const main = shell.querySelector(".main-body");
  const el = h("div", { class: "view", dataset: { view: name } });
  fill(main, el);
  current = { name, el };
  VIEWS[name].render(el, ctx, r);
  document.title = `${VIEWS[name].label} · Promptlings`;
  if (name === "battles" && r.arg) openReplay(r.arg, () => navigate("battles"));
  updateBanner();
  window.scrollTo({ top: 0 });
}

function showOnboarding(r) {
  shell = null;
  current = { name: "onboarding" };
  document.title = "Hatch your Promptling";
  fill(root, renderOnboarding(ctx, r));
}

// ---- shell --------------------------------------------------------------------------------

function brand() {
  return h("a", { class: "brand", href: "#/home", "aria-label": "Promptlings home" },
    gridCanvas(eggGrid("#f5c518")), pixelText("Promptlings"));
}

function navLinks(cls) {
  return h("nav", { class: cls, "aria-label": "Main" }, Object.entries(VIEWS).map(([key, v]) =>
    h("a", { href: `#/${key}`, dataset: { nav: key } }, icon(v.icon), h("span", {}, v.label))));
}

function showShell() {
  if (shell && shell.isConnected) return;
  const theme = themeButton();
  shell = h("div", { class: "shell" },
    h("aside", { class: "sidebar" },
      brand(),
      navLinks("nav"),
      h("div", { class: "sidebar-foot" },
        h("div", { class: "mini-slot" }),
        h("div", { class: "sidebar-tools" }, theme, phoneButton(),
          h("button", { class: "btn btn-ghost btn-small", onclick: () => releaseCreature() }, "Release…")))),
    h("main", { class: "main", id: "main" },
      h("div", { class: "mobile-top" }, brand(), h("div", { class: "mobile-mini" }), themeButton()),
      h("div", { class: "banner-slot" }),
      h("div", { class: "main-body" })),
    navLinks("tabbar"));
  fill(root, shell);
  updateMini();
}

function setActiveNav(name) {
  shell.querySelectorAll("[data-nav]").forEach((a) => {
    if (a.dataset.nav === name) a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
}

function updateMini() {
  if (!shell) return;
  const c = store.summary && store.summary.creature;
  const slot = shell.querySelector(".mini-slot");
  const mobile = shell.querySelector(".mobile-mini");
  if (!c || !slot) return;
  fill(slot, h("a", { class: "mini-card", href: "#/home", style: { textDecoration: "none", color: "inherit" } },
    spriteCanvas(c.sprite),
    h("div", { class: "who" }, h("b", {}, c.name), h("span", {}, `Lv ${c.level} ${c.species_name}`))));
  fill(mobile, h("span", { class: "badge badge-gold" }, `Lv ${c.level}`));
  const incoming = (store.summary.arena.incoming || []).length;
  shell.querySelectorAll('[data-nav="arena"]').forEach((a) => {
    const old = a.querySelector(".count");
    if (old) old.remove();
    if (incoming) a.append(h("span", { class: "count", "aria-label": `${incoming} incoming` }, String(incoming)));
  });
}

function updateBanner() {
  if (!shell) return;
  const slot = shell.querySelector(".banner-slot");
  clear(slot);
  const incoming = (store.summary && store.summary.arena.incoming) || [];
  if (!incoming.length || (current && current.name === "arena")) return;
  const ch = incoming[0];
  const more = incoming.length > 1 ? ` (+${incoming.length - 1} more)` : "";
  const accept = h("button", { class: "btn btn-good btn-small", onclick: () => answer(accept, "accept", ch) }, "Accept");
  const decline = h("button", { class: "btn btn-ghost btn-small", onclick: () => answer(decline, "decline", ch) }, "Decline");
  slot.append(h("div", { class: "banner", role: "alert" },
    spriteCanvas(ch.card.sprite),
    h("div", { class: "text" },
      h("b", {}, `${ch.from} challenges you!`), more,
      h("div", { class: "muted" }, `${ch.card.name} · ${ch.card.species_name} · lv ${ch.card.level_band} · power ${ch.card.power}`),
      ch.message ? h("div", { class: "quote" }, `“${ch.message}”`) : null),
    h("div", { class: "actions" }, accept, decline,
      h("a", { class: "btn btn-small", href: "#/arena" }, "Scout"))));
}

async function answer(button, action, ch) {
  try {
    await busy(button, post(`/api/${action}`, { id: ch.id }));
    toast(action === "accept" ? `Challenge accepted! The fight resolves when ${ch.from} syncs.` : "Challenge declined.",
          action === "accept" ? "good" : "info");
    await refresh();
    if (current && (current.name === "arena" || current.name === "home")) route();
  } catch (e) {
    toast(e.message, "bad");
  }
}

async function releaseCreature() {
  const c = store.summary && store.summary.creature;
  if (!c) return;
  const ok = await confirmDialog({
    title: `Release ${c.name}?`,
    text: `${c.name} the ${c.species_name} leaves for good: level, skills and record. Your token history is kept, so a new hatchling starts with a head start.`,
    confirm: `Release ${c.name}`, kind: "danger",
  });
  if (!ok) return;
  try {
    await post("/api/reset", {});
    toast(`${c.name} waves goodbye. A new egg is waiting!`);
    await refresh();
    navigate("hatch");
  } catch (e) {
    toast(e.message, "bad");
  }
}

// ---- data --------------------------------------------------------------------------------------

async function refresh() {
  const s = await get("/api/summary");
  const before = store.summary;
  store.summary = s;
  const c = s.creature;
  if (before && before.creature && c && c.level > before.creature.level) {
    toast(`Level up! ${c.name} reached Lv ${c.level}.`, "gold", 6000);
  }
  for (const n of s.news || []) {
    const key = `${n.time}|${n.text}`;
    if (!store.seenNews.has(key)) {
      if (before && n.kind !== "hatch") toast(n.text, n.kind === "unlock" ? "gold" : "info", 6000);
      store.seenNews.add(key);
    }
  }
  const oldIncoming = before ? before.arena.incoming.map((i) => i.id).join() : null;
  updateMini();
  if (oldIncoming !== null && oldIncoming !== s.arena.incoming.map((i) => i.id).join()) updateBanner();
  return s;
}

async function species() {
  if (!store.species) store.species = await get("/api/species");
  return store.species;
}

function startPolling() {
  clearInterval(pollTimer);
  pollTimer = setInterval(async () => {
    if (document.hidden) return;
    try {
      await refresh();
      if (current && current.el && current.el.refresh) current.el.refresh();
    } catch (_) { /* transient; next poll retries */ }
  }, POLL_MS);
}

const ctx = { store, refresh, species, navigate, route, updateBanner };

// ---- boot -----------------------------------------------------------------------------------------

function fatal(title, text) {
  fill(root, h("div", { class: "fatal" },
    gridCanvas(eggGrid("#ff5d6c", 2), "sprite"),
    h("h1", {}, title), h("p", { class: "muted" }, text)));
  root.querySelector("canvas").style.width = "128px";
}

async function boot() {
  applyTheme(parseRoute().params.get("theme") || storedTheme());
  const token = initToken();
  fill(root, h("div", { class: "loading" }, gridCanvas(eggGrid("#f5c518", 1)), "Waking up your Promptling…"));
  if (!token) {
    return fatal("Locked", "Open the link that `promptlings gui` printed in your terminal (it carries a one-time key).");
  }
  try {
    await Promise.all([refresh(), species()]);
  } catch (e) {
    if (e instanceof ApiError && e.status === 403) {
      return fatal("Key expired", "This link belongs to an older session. Use the link `promptlings gui` printed most recently.");
    }
    return fatal("Can't connect", e.message);
  }
  window.addEventListener("hashchange", route);
  window.matchMedia("(prefers-color-scheme: light)").addEventListener("change", updateThemeButtons);
  route();
  startPolling();
}

boot();
