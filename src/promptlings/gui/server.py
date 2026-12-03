"""Local HTTP server for the Promptlings GUI.

Security model (by default it only listens on 127.0.0.1; ``--share`` routes
from ``promptlings.remote`` let a phone reach it):

* every ``/api`` call must carry the per-run random token in the
  ``X-Promptlings-Token`` header (the token travels to the page in the URL
  fragment, which browsers never send to servers);
* ``/replay/<id>`` is loaded in an iframe, so it takes the token as ``?t=``;
* the Host header must be one the route allows (127.0.0.1 / localhost by
  default; blocks DNS rebinding) and POSTs with a foreign ``Origin`` are
  rejected;
* static files come only from ``gui/static`` by exact, whitelisted name.
"""

from __future__ import annotations

import html
import json
import os
import re
import secrets
import sys
import traceback
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import parse_qs, urlsplit

from promptlings import remote
from promptlings.arena import ArenaError
from promptlings.gui.api import ApiError, App

STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_NAME_RE = re.compile(r"^[a-z0-9_-]+\.(?:html|css|js|svg|png)$")
CONTENT_TYPES = {
    "html": "text/html; charset=utf-8", "css": "text/css; charset=utf-8",
    "js": "text/javascript; charset=utf-8", "svg": "image/svg+xml", "png": "image/png",
}
MAX_BODY = 256 * 1024
TOKEN_HEADER = "X-Promptlings-Token"
PAGE_CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; frame-src 'self'; "
            "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
REPLAY_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
              "img-src data: blob:; media-src blob:; frame-ancestors 'self'; base-uri 'none'")


class Handler(BaseHTTPRequestHandler):
    server_version = "Promptlings"
    sys_version = ""
    app: App
    token: str
    route: Optional[remote.Route] = None  # how the page is reached (None: local only)

    # -- plumbing --

    def log_message(self, format: str, *args: object) -> None:  # keep the terminal quiet
        return

    def _send(self, status: int, body: bytes, ctype: str, extra: Optional[dict] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, data: object) -> None:
        body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8")

    def _error(self, status: int, message: str) -> None:
        self._json(status, {"error": message})

    def _allowed_hosts(self) -> set[str]:
        if self.route is not None:
            return {h.lower() for h in self.route.allowed_hosts}
        port = self.server.server_address[1]
        return {f"127.0.0.1:{port}", f"localhost:{port}"}

    def _host_ok(self) -> bool:
        return (self.headers.get("Host") or "").lower() in self._allowed_hosts()

    def _origin_ok(self) -> bool:
        origin = self.headers.get("Origin")
        if origin is None:
            return True
        allowed = {f"{scheme}://{h}" for h in self._allowed_hosts() for scheme in ("http", "https")}
        if self.route is not None:
            allowed.add(self.route.base_url.lower().rstrip("/"))
        return origin.lower() in allowed

    def _token_ok(self, given: Optional[str]) -> bool:
        return bool(given) and secrets.compare_digest(str(given), self.token)

    def _body(self) -> dict:
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ApiError("bad Content-Length") from None
        if length > MAX_BODY:
            raise ApiError("request too large", 413)
        raw = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(raw.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError):
            raise ApiError("body must be JSON") from None
        if not isinstance(data, dict):
            raise ApiError("body must be a JSON object")
        return data

    # -- dispatch --

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        self._dispatch("GET")

    def do_POST(self) -> None:
        self._dispatch("POST")

    def _dispatch(self, method: str) -> None:
        self.app.touch()
        if not self._host_ok():
            return self._error(HTTPStatus.FORBIDDEN, "bad Host header")
        url = urlsplit(self.path)
        path, query = url.path, parse_qs(url.query)
        if method == "POST" and not self._origin_ok():
            return self._error(HTTPStatus.FORBIDDEN, "foreign origin")
        if path.startswith("/api/"):
            if not self._token_ok(self.headers.get(TOKEN_HEADER)):
                return self._error(HTTPStatus.FORBIDDEN, "missing or wrong token")
            return self._api(method, path, query)
        if method != "GET":
            return self._error(HTTPStatus.METHOD_NOT_ALLOWED, "method not allowed")
        if path.startswith("/replay/"):
            if not self._token_ok((query.get("t") or [None])[0]):
                return self._error(HTTPStatus.FORBIDDEN, "missing or wrong token")
            return self._replay(path[len("/replay/"):])
        if path in ("/", "/index.html"):
            return self._static("index.html")
        return self._static(path[len("/static/"):] if path.startswith("/static/") else "")

    def _static(self, name: str) -> None:
        if not STATIC_NAME_RE.match(name):
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        file = STATIC_DIR / name
        if not file.is_file() or file.resolve().parent != STATIC_DIR:
            return self._error(HTTPStatus.NOT_FOUND, "not found")
        ext = name.rsplit(".", 1)[1]
        extra = {"Content-Security-Policy": PAGE_CSP} if ext == "html" else None
        self._send(HTTPStatus.OK, file.read_bytes(), CONTENT_TYPES[ext], extra)

    def _replay(self, fid: str) -> None:
        try:
            page = self.app.replay_html(fid)
        except (ApiError, ArenaError) as exc:
            page = ("<!doctype html><meta charset='utf-8'><body style='margin:0;display:grid;place-items:center;"
                    "min-height:100vh;background:#0f0d1a;color:#aaa4cc;font:15px system-ui'>"
                    f"<p>Replay unavailable: {html.escape(str(exc))}</p>")
            return self._send(getattr(exc, "status", HTTPStatus.NOT_FOUND), page.encode("utf-8"),
                              CONTENT_TYPES["html"], {"Content-Security-Policy": REPLAY_CSP})
        self._send(HTTPStatus.OK, page.encode("utf-8"), CONTENT_TYPES["html"],
                   {"Content-Security-Policy": REPLAY_CSP})

    def _api(self, method: str, path: str, query: dict) -> None:
        route = ROUTES.get((method, path))
        if route is None:
            known = any(p == path for _, p in ROUTES)
            return self._error(HTTPStatus.METHOD_NOT_ALLOWED if known else HTTPStatus.NOT_FOUND,
                               "method not allowed" if known else "unknown endpoint")
        try:
            arg = self._body() if method == "POST" else query
            self._json(HTTPStatus.OK, route(self.app, arg))
        except ApiError as exc:
            self._error(exc.status, str(exc))
        except (ValueError, ArenaError) as exc:
            self._error(HTTPStatus.BAD_REQUEST, str(exc))
        except Exception as exc:  # pragma: no cover - surfaced to the page, logged for the user
            traceback.print_exc(file=sys.stderr)
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"internal error: {exc}")


def _int_arg(query: dict, key: str, default: int) -> int:
    try:
        return int((query.get(key) or [default])[0])
    except ValueError:
        raise ApiError(f"{key} must be a number") from None


ROUTES: dict[tuple[str, str], Callable[[App, dict], object]] = {
    ("GET", "/api/ping"): lambda app, q: {"ok": True, "pid": os.getpid()},
    ("GET", "/api/summary"): lambda app, q: app.summary(),
    ("GET", "/api/species"): lambda app, q: app.species(),
    ("GET", "/api/tree"): lambda app, q: app.tree(),
    ("GET", "/api/usage"): lambda app, q: app.usage(_int_arg(q, "days", 30)),
    ("GET", "/api/arena"): lambda app, q: app.arena_view(),
    ("GET", "/api/phone"): lambda app, q: app.phone_view(),
    ("GET", "/api/battles"): lambda app, q: app.battles(),
    ("POST", "/api/preview"): App.preview,
    ("POST", "/api/hatch"): App.hatch,
    ("POST", "/api/customize"): App.customize,
    ("POST", "/api/paint"): App.paint,
    ("POST", "/api/seal"): App.seal,
    ("POST", "/api/reset"): App.reset,
    ("POST", "/api/loadout"): App.loadout,
    ("POST", "/api/learn"): App.learn,
    ("POST", "/api/arena/setup"): App.arena_setup,
    ("POST", "/api/arena/sync"): App.arena_sync,
    ("POST", "/api/challenge"): App.challenge,
    ("POST", "/api/accept"): App.accept,
    ("POST", "/api/decline"): App.decline,
    ("POST", "/api/wild"): App.wild,
}


def make_server(port: int = 0, token: Optional[str] = None, app: Optional[App] = None,
                bind: str = "127.0.0.1", route: Optional[remote.Route] = None) -> ThreadingHTTPServer:
    """A ready-to-serve server on ``bind`` (``port`` 0 picks a free one).

    Until a ``route`` is attached (``set_route``) only 127.0.0.1 / localhost
    Host headers are accepted.
    """
    handler = type("PromptlingsHandler", (Handler,), {
        "app": app or App(), "token": token or secrets.token_urlsafe(24), "route": route})
    server = ThreadingHTTPServer((bind, port), handler)
    server.daemon_threads = True
    return server


def set_route(server: ThreadingHTTPServer, route: remote.Route) -> None:
    server.RequestHandlerClass.route = route


def token_of(server: ThreadingHTTPServer) -> str:
    return server.RequestHandlerClass.token
