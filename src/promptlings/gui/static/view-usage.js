// Usage: headline tiles, a per-day stacked bar chart by model, and a per-model table.

import { get } from "./api.js";
import { fmtInt, fmtTokens, h, progressBar, svg, toast, fill } from "./ui.js";
import { icon } from "./pixel.js";

const METRICS = { output: "Output", input: "Input", cache_read: "Cache reads", messages: "Messages" };
const RANGES = [7, 14, 30, 90];
const MAX_SERIES = 7; // the 8th slot is "Other"
const PAD = { l: 52, r: 8, t: 12, b: 28 };

const prefs = { days: 30, metric: "output" };

export function renderUsage(el) {
  const filters = h("div", { class: "filters" });
  const body = h("div", {}, h("div", { class: "loading" }, "Counting tokens…"));
  el.append(
    h("div", { class: "page-head" },
      h("div", {}, h("h1", {}, icon("usage"), "Token usage"),
        h("p", {}, "Read from your local Claude Code and Codex logs. Nothing leaves this machine.")),
      filters),
    body);

  const load = async () => {
    let data;
    try { data = await get(`/api/usage?days=${prefs.days}`); } catch (e) { toast(e.message, "bad"); return; }
    fill(filters, 
      seg("Range", RANGES.map((d) => [d, `${d}d`]), prefs.days, (d) => { prefs.days = d; load(); }),
      seg("Metric", Object.entries(METRICS), prefs.metric, (m) => { prefs.metric = m; load(); }));
    fill(body, view(data));
  };
  el.refresh = load;
  load();
}

function seg(label, options, value, onPick) {
  return h("div", { class: "seg", role: "group", "aria-label": label }, options.map(([v, text]) =>
    h("button", { "aria-pressed": String(v === value), onclick: () => onPick(v) }, text)));
}

/** Stable colors: models ranked by all-time output keep their slot when the range changes. */
function seriesOf(data) {
  const all = Object.keys(data.all_time).sort((a, b) => data.all_time[b].output - data.all_time[a].output
    || data.all_time[b].input - data.all_time[a].input);
  const named = all.slice(0, MAX_SERIES);
  const color = {};
  named.forEach((m, i) => { color[m] = `var(--series-${i + 1})`; });
  const keyOf = (m) => (named.includes(m) ? m : "Other");
  const keys = named.filter((m) => data.models.includes(m));
  if (data.models.some((m) => !named.includes(m))) keys.push("Other");
  color.Other = "var(--dim)";
  return { keys, color, keyOf };
}

function view(data) {
  const metric = prefs.metric;
  const { keys, color, keyOf } = seriesOf(data);
  const days = data.series.map((d) => {
    const vals = {};
    for (const [model, m] of Object.entries(d.models)) {
      const k = keyOf(model);
      vals[k] = (vals[k] || 0) + (m[metric] || 0);
    }
    return { date: d.date, vals, total: Object.values(vals).reduce((a, b) => a + b, 0) };
  });
  const sum = (k) => Object.values(data.totals).reduce((a, m) => a + (m[k] || 0), 0);
  const active = data.series.filter((d) => Object.values(d.models).some((m) => m.messages || m.output)).length;
  const fmt = metric === "messages" ? fmtInt : fmtTokens;

  if (!data.models.length) {
    return h("div", { class: "empty" }, `No token usage in the last ${data.days} days. Use Claude Code or Codex and come back!`);
  }
  return h("div", { style: { display: "grid", gap: "1.2rem" } },
    h("div", { class: "tiles", style: { margin: 0 } },
      tile("Output tokens", fmtTokens(sum("output"))), tile("Input tokens", fmtTokens(sum("input"))),
      tile("Messages", fmtInt(sum("messages"))), tile("Active days", `${active}/${data.days}`)),
    h("section", { class: "panel" },
      h("div", { class: "panel-head" }, h("h2", {}, `${METRICS[metric]} per day`),
        h("span", { class: "dim", style: { fontSize: ".8rem" } }, `since ${data.since}`)),
      chart(days, keys, color, fmt),
      h("div", { class: "legend" }, keys.map((k) => h("span", {}, h("i", { style: { background: color[k] } }), k)))),
    h("section", { class: "panel" },
      h("h2", {}, "Per model"),
      h("div", { class: "table-scroll" }, modelTable(data, keys, color, keyOf, metric))));
}

function tile(label, value) {
  return h("div", { class: "panel tile" }, h("span", {}, label), h("b", {}, value));
}

function niceMax(v) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  for (const m of [1, 2, 2.5, 5, 10]) if (m * p >= v) return m * p;
  return 10 * p;
}

function chart(days, keys, color, fmt) {
  const narrow = window.innerWidth < 600; // keep labels readable on phones
  const W = narrow ? 420 : 820, H = narrow ? 300 : 280;
  const max = niceMax(Math.max(...days.map((d) => d.total)));
  const iw = W - PAD.l - PAD.r, ih = H - PAD.t - PAD.b;
  const step = iw / days.length;
  const bw = Math.max(2, Math.min(28, step * 0.72));
  const y = (v) => PAD.t + ih - (v / max) * ih;
  const parts = [];
  for (let i = 0; i <= 4; i++) {
    const v = (max * i) / 4;
    parts.push(svg("line", { x1: PAD.l, x2: W - PAD.r, y1: y(v), y2: y(v), class: "grid" }),
      svg("text", { x: PAD.l - 8, y: y(v) + 4, "text-anchor": "end" }, fmt(v)));
  }
  const every = Math.ceil(days.length / (narrow ? 4 : 8));
  const wrap = h("div", { class: "chart-wrap" });
  const tip = h("div", { class: "tooltip", hidden: true });
  days.forEach((d, i) => {
    const x = PAD.l + i * step + (step - bw) / 2;
    let acc = 0;
    keys.forEach((k) => {
      const v = d.vals[k] || 0;
      if (!v) return;
      const y0 = y(acc), y1 = y(acc + v);
      acc += v;
      const hgt = Math.max(1, y0 - y1 - 2);
      parts.push(svg("rect", { x, y: y1, width: bw, height: hgt, rx: Math.min(3, bw / 3), fill: color[k] }));
    });
    const last = i === days.length - 1;
    if ((i % every === 0 && (last || days.length - 1 - i >= every * 0.6)) || last) {
      parts.push(svg("text", { x: x + bw / 2, y: H - 8, "text-anchor": "middle" }, d.date.slice(5)));
    }
  });
  // hover / focus targets per day (bigger than the bars)
  days.forEach((d, i) => {
    const hit = svg("rect", { x: PAD.l + i * step, y: PAD.t, width: step, height: ih, class: "hit", tabindex: "0",
      "aria-label": `${d.date}: ${fmt(d.total)}` });
    const show = () => {
      hit.classList.add("on");
      fill(tip, h("b", {}, d.date), h("div", { class: "row" }, h("span", {}, "Total"), h("b", {}, fmt(d.total))),
        keys.filter((k) => d.vals[k]).map((k) => h("div", { class: "row" },
          h("span", {}, h("i", { style: { width: "10px", height: "10px", borderRadius: "3px", background: color[k], display: "inline-block" } }), k),
          h("span", {}, fmt(d.vals[k])))));
      tip.hidden = false;
      const frac = (PAD.l + (i + 0.5) * step) / W;
      const left = frac * wrap.clientWidth;
      tip.style.left = `${Math.min(Math.max(0, left - 90), wrap.clientWidth - 200)}px`;
      tip.style.top = "0px";
    };
    const hide = () => { hit.classList.remove("on"); tip.hidden = true; };
    hit.addEventListener("mouseenter", show);
    hit.addEventListener("focus", show);
    hit.addEventListener("mouseleave", hide);
    hit.addEventListener("blur", hide);
    hit.addEventListener("click", show);
    parts.push(hit);
  });
  wrap.append(svg("svg", { class: "chart", viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Tokens per day by model" }, parts), tip);
  return wrap;
}

function modelTable(data, keys, color, keyOf, metric) {
  const rows = data.models.map((m) => [m, data.totals[m]]);
  const total = rows.reduce((a, [, t]) => a + (t[metric] || 0), 0) || 1;
  return h("table", { class: "table" },
    h("thead", {}, h("tr", {}, h("th", {}, "Model"), h("th", { class: "num" }, "Input"), h("th", { class: "num" }, "Output"),
      h("th", { class: "num" }, "Cache reads"), h("th", { class: "num" }, "Messages"), h("th", {}, `Share of ${METRICS[metric].toLowerCase()}`))),
    h("tbody", {}, rows.map(([m, t]) => {
      const pct = Math.round((100 * (t[metric] || 0)) / total);
      return h("tr", {},
        h("td", {}, h("span", { class: "model-name" }, h("i", { style: { background: color[keyOf(m)] } }), m)),
        h("td", { class: "num" }, fmtTokens(t.input)), h("td", { class: "num" }, fmtTokens(t.output)),
        h("td", { class: "num" }, fmtTokens(t.cache_read)), h("td", { class: "num" }, fmtInt(t.messages)),
        h("td", {}, h("div", { class: "share" }, progressBar(pct, color[keyOf(m)]), h("span", {}, `${pct}%`))));
    })));
}
