// Battles: practice and arena fights; each opens its animated replay in a modal.

import { get, post, replayUrl } from "./api.js";
import { busy, h, modal, timeAgo, toast, fill } from "./ui.js";
import { icon, spriteCanvas } from "./pixel.js";

export function renderBattles(el, ctx) {
  const wild = h("button", { class: "btn btn-primary" }, icon("swords"), "Wild battle");
  wild.addEventListener("click", async () => {
    try {
      const res = await busy(wild, post("/api/wild", {}));
      ctx.navigate(`battles/${res.id}`);
    } catch (e) { toast(e.message, "bad"); }
  });
  const list = h("div", { class: "battles" }, h("div", { class: "loading" }, "Loading battles…"));
  el.append(
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, icon("battles"), "Battles"),
        h("p", {}, "Every fight is recorded. Open one to watch the replay or download it as a video.")),
      wild),
    list);
  const load = async () => {
    let data;
    try { data = await get("/api/battles"); } catch (e) { toast(e.message, "bad"); return; }
    fill(list, data.battles.length
      ? data.battles.map((b) => row(b, ctx))
      : h("div", { class: "empty" }, "No battles yet. Start a wild battle to warm up!"));
  };
  el.refresh = load;
  load();
}

function row(b, ctx) {
  const title = b.kind === "wild" ? `${b.a.name} vs a wild ${b.b.species_name}` : `${b.a.name} (@${b.a.trainer}) vs ${b.b.name} (@${b.b.trainer})`;
  return h("button", { class: "bcard", onclick: () => ctx.navigate(`battles/${b.id}`), "aria-label": `Watch replay: ${title}` },
    h("div", { class: "vs" }, spriteCanvas(b.a.sprite), h("span", { class: "x" }, "VS"), spriteCanvas(b.b.sprite, "sprite flip")),
    h("div", {},
      h("div", { class: "title" }, title),
      h("div", { class: "sub" },
        h("span", { class: "badge" }, b.kind === "wild" ? "practice" : "arena"),
        h("span", {}, `${b.rounds} rounds`), h("span", {}, timeAgo(b.time)))),
    h("div", { class: "result" },
      h("span", { class: `badge ${b.won ? "badge-good" : "badge-bad"}` }, b.won ? "Victory" : "Defeat"),
      h("span", { class: "play", "aria-hidden": "true" }, icon("play"))));
}

export function openReplay(id, onClose) {
  const frame = h("iframe", { class: "replay-frame", src: replayUrl(id), title: "Battle replay", allow: "autoplay" });
  modal({ title: "Battle replay", body: frame, wide: true, onClose, className: "replay-modal" });
}
