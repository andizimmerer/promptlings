// Talking to the local server. The per-run token arrives in the URL fragment
// (#t=...), is kept in sessionStorage (survives reloads) and sent as a header.

const KEY = "promptlings-token";
let token = null;

export function initToken() {
  const m = location.hash.match(/[#&?]t=([A-Za-z0-9_-]+)/);
  if (m) {
    token = m[1];
    try { sessionStorage.setItem(KEY, token); } catch (_) { /* private mode */ }
    const rest = location.hash.replace(/[#&?]t=[A-Za-z0-9_-]+/, "").replace(/^#?&/, "#");
    history.replaceState(null, "", location.pathname + (rest && rest !== "#" ? rest : "#/"));
  } else {
    try { token = sessionStorage.getItem(KEY); } catch (_) { token = null; }
  }
  return token;
}

export function getToken() {
  return token;
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function api(method, path, body) {
  const opts = { method, headers: { "X-Promptlings-Token": token || "" } };
  if (body !== undefined) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  }
  let res;
  try {
    res = await fetch(path, opts);
  } catch (_) {
    throw new ApiError("Can't reach Promptlings. Is `promptlings gui` still running?", 0);
  }
  let data = null;
  try { data = await res.json(); } catch (_) { data = null; }
  if (!res.ok) throw new ApiError((data && data.error) || `HTTP ${res.status}`, res.status);
  return data;
}

export const get = (path) => api("GET", path);
export const post = (path, body = {}) => api("POST", path, body);

export function replayUrl(id) {
  return `/replay/${encodeURIComponent(id)}?t=${encodeURIComponent(token || "")}`;
}
