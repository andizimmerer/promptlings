// DOM helpers, formatting, toasts and modals. No innerHTML with data: everything
// user- or coworker-provided goes through text nodes.

export function h(tag, attrs, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k === "style" && typeof v === "object") {
      for (const [prop, val] of Object.entries(v)) {
        if (prop.startsWith("--")) el.style.setProperty(prop, val);
        else el.style[prop] = val;
      }
    }
    else if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else if (k === "dataset") Object.assign(el.dataset, v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  append(el, children);
  return el;
}

export function append(el, children) {
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

/** Replace an element's children (arrays are flattened). */
export function fill(el, ...children) {
  return append(clear(el), children);
}

export function clear(el) {
  while (el.firstChild) el.removeChild(el.firstChild);
  return el;
}

const SVG_NS = "http://www.w3.org/2000/svg";
export function svg(tag, attrs, ...children) {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined) continue;
    if (k.startsWith("on") && typeof v === "function") el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const c of children.flat(Infinity)) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

export function fmtTokens(n) {
  n = Number(n) || 0;
  for (const [size, suffix] of [[1e9, "B"], [1e6, "M"], [1e3, "k"]]) {
    if (n >= size) {
      const v = n / size;
      return (v < 10 || (v < 100 && suffix !== "k") ? v.toFixed(1) : v.toFixed(0)) + suffix;
    }
  }
  return String(n);
}

export function fmtInt(n) {
  return (Number(n) || 0).toLocaleString("en-US");
}

export function timeAgo(t) {
  if (!t) return "";
  const ms = typeof t === "number" ? t * 1000 : Date.parse(t);
  if (!ms) return "";
  const s = Math.max(0, (Date.now() - ms) / 1000);
  if (s < 60) return "just now";
  if (s < 3600) return `${Math.floor(s / 60)} min ago`;
  if (s < 86400) return `${Math.floor(s / 3600)} h ago`;
  const d = Math.floor(s / 86400);
  return d === 1 ? "yesterday" : `${d} days ago`;
}

export function cap(s) {
  s = String(s || "");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

export function debounce(fn, ms) {
  let t = null;
  return (...args) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...args), ms);
  };
}

// ---- toasts ---------------------------------------------------------------

export function toast(message, kind = "info", ms = 4200) {
  let box = document.getElementById("toasts");
  if (!box) {
    box = h("div", { id: "toasts", class: "toasts", role: "status", "aria-live": "polite" });
    document.body.append(box);
  }
  const t = h("div", { class: `toast toast-${kind}` }, message);
  box.append(t);
  requestAnimationFrame(() => t.classList.add("in"));
  setTimeout(() => {
    t.classList.remove("in");
    setTimeout(() => t.remove(), 300);
  }, ms);
}

// ---- modal ----------------------------------------------------------------

let openModal = null;

export function modal({ title, body, actions = [], wide = false, onClose = null, className = "" }) {
  closeModal();
  const previous = document.activeElement;
  const close = () => {
    if (openModal !== handle) return;
    openModal = null;
    overlay.classList.remove("in");
    document.removeEventListener("keydown", onKey, true);
    setTimeout(() => overlay.remove(), 200);
    if (previous && previous.focus) previous.focus();
    if (onClose) onClose();
  };
  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); close(); }
    if (e.key === "Tab") trapFocus(e, dialog);
  };
  const titleId = "modal-title-" + Math.random().toString(36).slice(2, 8);
  const dialog = h("div", { class: `modal ${wide ? "modal-wide" : ""} ${className}`, role: "dialog",
                            "aria-modal": "true", "aria-labelledby": titleId },
    h("div", { class: "modal-head" },
      h("h2", { id: titleId, class: "pixel-title" }, title),
      h("button", { class: "icon-btn", "aria-label": "Close", onclick: close }, "×")),
    h("div", { class: "modal-body" }, body),
    actions.length ? h("div", { class: "modal-actions" }, actions.map((a) =>
      h("button", { class: `btn ${a.kind ? "btn-" + a.kind : ""}`, onclick: () => a.run(close) }, a.label))) : null);
  const overlay = h("div", { class: "overlay", onmousedown: (e) => { if (e.target === overlay) close(); } }, dialog);
  document.body.append(overlay);
  document.addEventListener("keydown", onKey, true);
  requestAnimationFrame(() => {
    overlay.classList.add("in");
    const focusable = dialog.querySelector(".modal-actions .btn-primary, .modal-actions .btn-danger, .modal-body button, .modal-body input, .icon-btn");
    if (focusable) focusable.focus();
  });
  const handle = { close, dialog };
  openModal = handle;
  return handle;
}

export function closeModal() {
  if (openModal) openModal.close();
}

function trapFocus(e, root) {
  const items = [...root.querySelectorAll("button, [href], input, textarea, select, iframe, [tabindex]:not([tabindex='-1'])")]
    .filter((x) => !x.disabled && x.offsetParent !== null);
  if (!items.length) return;
  const first = items[0], last = items[items.length - 1];
  if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
  else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
}

export function confirmDialog({ title, text, confirm = "Confirm", kind = "primary" }) {
  return new Promise((resolve) => {
    let answered = false;
    modal({
      title, body: h("p", { class: "modal-text" }, text),
      actions: [
        { label: "Cancel", run: (close) => close() },
        { label: confirm, kind, run: (close) => { answered = true; close(); } },
      ],
      onClose: () => resolve(answered),
    });
  });
}

// ---- small widgets ---------------------------------------------------------

export function statBar(label, value, max, color) {
  const pct = Math.max(2, Math.min(100, (100 * value) / max));
  return h("div", { class: "stat" },
    h("span", { class: "stat-label" }, label),
    h("span", { class: "stat-track" }, h("span", { class: "stat-fill", style: { width: pct + "%", background: color || "" } })),
    h("span", { class: "stat-value" }, String(value)));
}

export function progressBar(pct, color, label) {
  return h("div", { class: "progress", role: "progressbar", "aria-valuenow": String(pct), "aria-valuemin": "0",
                    "aria-valuemax": "100", "aria-label": label || `${pct}%` },
    h("span", { class: "progress-fill", style: { width: Math.max(0, Math.min(100, pct)) + "%", background: color || "" } }));
}

export function busy(button, promise) {
  button.disabled = true;
  button.classList.add("is-busy");
  return Promise.resolve(promise).finally(() => {
    button.disabled = false;
    button.classList.remove("is-busy");
  });
}
