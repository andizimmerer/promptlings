"""Starting, reusing and stopping the GUI server (``promptlings gui``).

By default the server runs as a detached background process, so the command
returns within a few seconds (agents call it from non-interactive shells).
The running server describes itself in ``paths.home()/gui.json`` (private:
it holds the access token) and removes it on exit. It exits on its own after
``IDLE_TIMEOUT`` seconds without any HTTP request, closing its route (and any
tunnel) on the way out.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path
from typing import Callable, Optional

from promptlings import paths, qr, remote
from promptlings.arena import _write_json, read_json
from promptlings.gui import server as gui_server
from promptlings.gui.api import App

IDLE_TIMEOUT = 30 * 60  # seconds without requests before the server exits
START_TIMEOUT = 45.0  # a tunnel may take ~25 s to come up
STOP_TIMEOUT = 5.0
LOG_MAX = 256 * 1024
_PACKAGE = Path(__file__).resolve().parent.parent


def code_version() -> str:
    """Identifies this copy of the code (install path + file times): a plugin update changes it."""
    import hashlib

    files = sorted(p for p in _PACKAGE.rglob("*") if p.suffix in (".py", ".js", ".css", ".html") and p.is_file())
    digest = hashlib.sha1(str(_PACKAGE).encode())
    for f in files:
        digest.update(f"{f.relative_to(_PACKAGE)}:{f.stat().st_mtime_ns}:{f.stat().st_size}".encode())
    return digest.hexdigest()[:16]


def info_path() -> Path:
    return paths.home() / "gui.json"


def log_path() -> Path:
    return paths.home() / "logs" / "gui.log"


# ---- the running server ---------------------------------------------------------


class IdleWatch:
    """Stops ``stop`` once ``idle_for()`` exceeds ``timeout`` (checked every ``every`` s)."""

    def __init__(self, idle_for: Callable[[], float], stop: Callable[[], None], timeout: float = IDLE_TIMEOUT,
                 every: float = 15.0):
        self.idle_for, self.stop, self.timeout, self.every = idle_for, stop, timeout, every
        self._done = threading.Event()
        self.fired = False

    def check(self) -> bool:
        """Stop the server if it has been idle too long; True if it did."""
        if not self.fired and self.idle_for() >= self.timeout:
            self.fired = True
            self.stop()
        return self.fired

    def run(self) -> None:
        while not self._done.wait(self.every):
            if self.check():
                return

    def start(self) -> "IdleWatch":
        threading.Thread(target=self.run, daemon=True, name="gui-idle").start()
        return self

    def cancel(self) -> None:
        self._done.set()


def info_for(srv, route: remote.Route) -> dict:
    port = srv.server_address[1]
    token = gui_server.token_of(srv)
    loopback = srv.server_address[0] in ("127.0.0.1", "0.0.0.0")
    return {
        "pid": os.getpid(), "port": port, "url": route.url(token),
        "local_url": f"http://127.0.0.1:{port}/#t={token}" if loopback else route.url(token),
        "kind": route.kind, "private": route.private, "note": route.note, "started": int(time.time()),
        "code": code_version(),
    }


def serve(share: str = "auto", port: int = 0, explicit: bool = False, idle_timeout: float = IDLE_TIMEOUT,
          on_ready: Optional[Callable[[dict], None]] = None) -> int:
    """Run the server in this process until Ctrl-C, SIGTERM or the idle timeout."""
    try:
        mode, bind = remote.plan(share)
        srv = gui_server.make_server(port, bind=bind)
    except (ValueError, OSError) as exc:
        print(f"Can't start the GUI: {exc}", file=sys.stderr)
        return 1
    route = None
    watch = None
    try:
        route = remote.choose(mode, srv.server_address[1], explicit=explicit)
        gui_server.set_route(srv, route)
        info = info_for(srv, route)
        _write_json(info_path(), info, private=True)
        app: App = srv.RequestHandlerClass.app
        app.phone = {k: info[k] for k in ("url", "kind", "private", "note")}
        watch = IdleWatch(app.idle_for, lambda: threading.Thread(target=srv.shutdown, daemon=True).start(),
                          idle_timeout, every=min(15.0, max(0.05, idle_timeout / 4))).start()
        if threading.current_thread() is threading.main_thread():
            signal.signal(signal.SIGTERM, _raise_interrupt)
        if on_ready:
            on_ready(info)
        srv.serve_forever()
        if watch.fired:
            print("Stopped after being idle for a while. Run `promptlings gui` to start it again.")
    except KeyboardInterrupt:
        print("\nBye! Your Promptling waves goodbye.")
    except (ValueError, RuntimeError) as exc:
        print(f"Can't start the GUI: {exc}", file=sys.stderr)
        return 1
    finally:
        if watch:
            watch.cancel()
        srv.server_close()
        if route:
            route.close()
        current = read_json(info_path())
        if current and current.get("pid") == os.getpid():
            info_path().unlink(missing_ok=True)
    return 0


def _raise_interrupt(signum, frame):  # SIGTERM from `promptlings gui --stop`
    raise KeyboardInterrupt


# ---- finding / starting / stopping ----------------------------------------------------


def _pid_alive(pid: object) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name != "posix":
        return True  # the ping decides
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def ping(info: dict, timeout: float = 1.5) -> bool:
    token = str(info.get("local_url", "")).partition("#t=")[2]
    base = str(info.get("local_url", "")).partition("/#")[0]
    if not token or not base.startswith("http"):
        return False
    req = urllib.request.Request(f"{base}/api/ping", headers={"X-Promptlings-Token": token})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res:
            return json.loads(res.read()).get("pid") == info.get("pid")
    except (OSError, ValueError):
        return False


def running() -> Optional[dict]:
    """The live server's info, or None (a stale gui.json is removed)."""
    info = read_json(info_path())
    if not info:
        return None
    if _pid_alive(info.get("pid")) and ping(info):
        if info.get("code") == code_version():
            return info
        stop()  # started by an older (or another) copy of Promptlings: restart with this code
        return None
    if not _pid_alive(info.get("pid")):
        info_path().unlink(missing_ok=True)
    return None


def spawn(share: str, port: int) -> subprocess.Popen:
    log = log_path()
    log.parent.mkdir(parents=True, exist_ok=True)
    if log.exists() and log.stat().st_size > LOG_MAX:
        log.unlink()
    src = str(Path(__file__).resolve().parent.parent.parent)
    env = dict(os.environ, PYTHONPATH=os.pathsep.join(filter(None, [src, os.environ.get("PYTHONPATH")])))
    cmd = [sys.executable, "-m", "promptlings", "gui", "--foreground", "--no-open", "--quiet",
           "--share", share, "--port", str(port)]
    with open(log, "a", encoding="utf-8") as out:
        return subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, env=env,
                                start_new_session=True, close_fds=True)


def start_detached(share: str, port: int, timeout: float = START_TIMEOUT) -> dict:
    """Start the background server and wait until it answers; raises RuntimeError on failure."""
    old = read_json(info_path())
    proc = spawn(share, port)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        info = read_json(info_path())
        if info and info != old and info.get("pid") == proc.pid and ping(info):
            proc.returncode = 0  # detached on purpose: never reaped here (silences ResourceWarning)
            return info
        if proc.poll() is not None:
            tail = log_path().read_text(encoding="utf-8", errors="replace").strip().splitlines()[-3:]
            raise RuntimeError("the GUI server stopped right away" + (": " + " ".join(tail) if tail else ""))
        time.sleep(0.1)
    proc.terminate()
    raise RuntimeError(f"the GUI server didn't come up within {timeout:.0f}s (see {log_path()})")


def stop() -> bool:
    """Stop the background server; True if one was running."""
    info = read_json(info_path())
    if not info or not _pid_alive(info.get("pid")):
        info_path().unlink(missing_ok=True)
        return False
    try:
        os.kill(info["pid"], signal.SIGTERM)
    except OSError:
        info_path().unlink(missing_ok=True)
        return False
    deadline = time.monotonic() + STOP_TIMEOUT
    while time.monotonic() < deadline and info_path().exists() and _pid_alive(info["pid"]):
        time.sleep(0.05)
    info_path().unlink(missing_ok=True)
    return True


# ---- output -----------------------------------------------------------------------------


def _highlight(text: str) -> str:
    return f"\x1b[1;33m{text}\x1b[0m" if sys.stdout.isatty() and "NO_COLOR" not in os.environ else text


def announce(info: dict, open_browser: bool = True, share: str = "auto") -> None:
    """Print where to find the GUI and open it in a browser on a desktop."""
    print(f"Promptlings GUI: {info['url']}")
    if info.get("kind") != "local":
        print(qr.terminal(info["url"], color=sys.stdout.isatty()))
        if info.get("note"):
            print(info["note"] if info.get("private", True) else _highlight(info["note"]))
    if remote.headless():
        if info.get("kind") == "local" and share != "local":
            print(remote.hint(info["port"]))
    elif open_browser:
        webbrowser.open(info["url"] if info.get("kind") == "tailscale" else info["local_url"])
    print("It stops by itself after 30 idle minutes; `promptlings gui --stop` stops it now.")


def main(share: str = "auto", port: int = 0, foreground: bool = False, open_browser: bool = True,
         as_json: bool = False, do_stop: bool = False, quiet: bool = False) -> int:
    if do_stop:
        print("Stopped the Promptlings GUI." if stop() else "The Promptlings GUI isn't running.")
        return 0
    explicit = share != "auto"
    if foreground:
        def ready(info: dict) -> None:
            if as_json:
                print(json.dumps(info, indent=1), flush=True)
            elif not quiet:
                announce(info, open_browser, share)
                print("Running in the foreground; press Ctrl-C to stop.", flush=True)
        return serve(share, port, explicit=explicit, on_ready=ready)
    info = running()
    if info is None:
        try:
            info = start_detached(share, port)
        except RuntimeError as exc:
            print(f"Can't start the GUI: {exc}")
            return 1
    if as_json:
        print(json.dumps(info, indent=1))
    else:
        announce(info, open_browser, share)
    return 0
