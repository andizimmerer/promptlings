"""How a phone reaches the GUI: local, LAN, Tailscale, cloud dev boxes, or a public tunnel.

``choose(mode, port)`` returns a :class:`Route` saying where the server should
listen, which ``Host`` headers to accept, and the URL to show (and put in a QR
code). Private routes are preferred; a public tunnel is the last resort, used
automatically only on a headless machine that has no private route.
"""

from __future__ import annotations

import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple
from urllib.parse import urlsplit

MODES = ("auto", "local", "lan", "tailscale", "tunnel")
TUNNEL_TIMEOUT = 25  # seconds to wait for a tunnel URL


@dataclass
class Route:
    kind: str  # local | lan | tailscale | codespaces | gitpod | tunnel
    base_url: str  # e.g. http://192.168.1.5:51234 (no trailing slash)
    bind: str = "127.0.0.1"
    allowed_hosts: List[str] = field(default_factory=list)
    private: bool = True
    note: str = ""
    process: Optional[subprocess.Popen] = None

    def url(self, token: str) -> str:
        return f"{self.base_url}/#t={token}"

    def close(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()


def _host_of(url: str) -> str:
    return urlsplit(url).netloc


def local_route(port: int) -> Route:
    return Route("local", f"http://127.0.0.1:{port}", allowed_hosts=[f"127.0.0.1:{port}", f"localhost:{port}"])


# ---- private routes ------------------------------------------------------------


def lan_ip() -> Optional[str]:
    """This machine's address on the local network (no packets are sent)."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ip = s.getsockname()[0]
    except OSError:
        return None
    return None if ip.startswith("127.") else ip


def tailscale_ip(run: Callable = subprocess.run) -> Optional[str]:
    if not shutil.which("tailscale"):
        return None
    try:
        out = run(["tailscale", "ip", "-4"], capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return None
    ip = (out.stdout or "").strip().splitlines()[:1]
    return ip[0] if ip and out.returncode == 0 else None


def cloud_dev_route(port: int, env: Optional[dict] = None) -> Optional[Route]:
    """GitHub Codespaces / Gitpod forward ports to an authenticated HTTPS URL."""
    env = os.environ if env is None else env
    if env.get("CODESPACES") == "true" and env.get("CODESPACE_NAME"):
        domain = env.get("GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN", "app.github.dev")
        base = f"https://{env['CODESPACE_NAME']}-{port}.{domain}"
        return Route("codespaces", base, allowed_hosts=[_host_of(base)] + local_route(port).allowed_hosts,
                     note="Forwarded by Codespaces: sign in to GitHub on your phone to open it. "
                          "Keep the port's visibility 'Private' in the Ports panel.")
    workspace = env.get("GITPOD_WORKSPACE_URL")
    if workspace:
        parts = urlsplit(workspace)
        base = f"https://{port}-{parts.netloc}"
        return Route("gitpod", base, allowed_hosts=[_host_of(base)] + local_route(port).allowed_hosts,
                     note="Forwarded by Gitpod: sign in on your phone to open it.")
    return None


def lan_route(port: int, ip: Optional[str]) -> Optional[Route]:
    if not ip:
        return None
    return Route("lan", f"http://{ip}:{port}", bind="0.0.0.0",
                 allowed_hosts=[f"{ip}:{port}"] + local_route(port).allowed_hosts,
                 note="Reachable by devices on the same network. Plain HTTP: anyone with the link "
                      "can use your Promptling while this runs.")


def tailscale_route(port: int, ip: Optional[str]) -> Optional[Route]:
    if not ip:
        return None
    return Route("tailscale", f"http://{ip}:{port}", bind=ip,
                 allowed_hosts=[f"{ip}:{port}"] + local_route(port).allowed_hosts,
                 note="Private to your tailnet: open it on a phone running Tailscale.")


# ---- public tunnel (explicit opt-in) ---------------------------------------------

_TUNNELS = (
    ("cloudflared", lambda port: ["cloudflared", "tunnel", "--no-autoupdate", "--url", f"http://127.0.0.1:{port}"],
     re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")),
    ("ssh", lambda port: ["ssh", "-T", "-o", "StrictHostKeyChecking=accept-new", "-o", "ServerAliveInterval=30",
                          "-o", "ExitOnForwardFailure=yes", "-R", f"80:127.0.0.1:{port}", "nokey@localhost.run"],
     re.compile(r"https://[a-z0-9-]+\.(?:lhr\.life|localhost\.run)")),
)


def _wait_for_url(proc: subprocess.Popen, pattern: re.Pattern, timeout: float) -> Optional[str]:
    found: List[str] = []

    def reader() -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            match = pattern.search(line)
            if match:
                found.append(match.group(0))
                return

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and not found and proc.poll() is None:
        time.sleep(0.1)
    return found[0] if found else None


def tunnel_route(port: int, popen: Callable = subprocess.Popen) -> Route:
    """Open a temporary public HTTPS tunnel (cloudflared, else localhost.run over ssh)."""
    for tool, command, pattern in _TUNNELS:
        if not shutil.which(tool):
            continue
        proc = popen(command(port), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                     stderr=subprocess.STDOUT, text=True, bufsize=1)
        url = _wait_for_url(proc, pattern, TUNNEL_TIMEOUT)
        if url:
            service = "Cloudflare" if tool == "cloudflared" else "localhost.run"
            return Route("tunnel", url, allowed_hosts=[_host_of(url)] + local_route(port).allowed_hosts,
                         private=False, process=proc,
                         note=f"PUBLIC tunnel via {service}: anyone with the link can use your Promptling "
                              f"until you stop it, and {service} relays the traffic.")
        proc.terminate()
    raise RuntimeError("couldn't open a tunnel: install cloudflared, or make sure `ssh` works "
                       "(it uses localhost.run)")


# ---- choosing ------------------------------------------------------------------


def headless(env: Optional[dict] = None) -> bool:
    """True on machines without a local browser (SSH sessions, servers)."""
    env = os.environ if env is None else env
    if env.get("SSH_CONNECTION") or env.get("SSH_TTY"):
        return True
    return os.name == "posix" and not env.get("DISPLAY") and not env.get("WAYLAND_DISPLAY") \
        and not os.path.exists("/System/Library")  # macOS always has a display


def plan(mode: str, env: Optional[dict] = None) -> Tuple[str, str]:
    """(concrete mode, address to bind) for ``mode``, without side effects.

    ``auto`` picks the best route that lets a phone in: a cloud dev box's
    forwarded URL, then Tailscale, then the local network on a desktop, and on a
    headless machine with none of those a temporary HTTPS tunnel.
    """
    env = os.environ if env is None else env
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; choose from {', '.join(MODES)}")
    if mode == "auto":
        if cloud_dev_route(0, env):
            mode = "cloud"
        elif tailscale_ip():
            mode = "tailscale"
        elif not headless(env):
            mode = "lan" if lan_ip() else "local"
        else:
            mode = "tunnel" if any(shutil.which(tool) for tool, _, _ in _TUNNELS) else "local"
    bind = {"lan": "0.0.0.0", "tailscale": tailscale_ip() or "127.0.0.1"}.get(mode, "127.0.0.1")
    return mode, bind


def choose(mode: str, port: int, env: Optional[dict] = None, explicit: bool = False) -> Route:
    """The route for a mode from :func:`plan` (call after the server listens: a tunnel connects to it).

    Unless the user asked for this mode ``explicit``-ly, failures fall back to local.
    """
    env = os.environ if env is None else env
    if mode == "auto":
        mode, _ = plan(mode, env)
    if mode == "cloud":
        route = cloud_dev_route(port, env)
        if route:
            return route
        mode = "local"
    if mode == "tunnel":
        try:
            return tunnel_route(port)
        except RuntimeError:
            if explicit:
                raise
            return local_route(port)
    if mode == "lan":
        route = lan_route(port, lan_ip())
        if route is None and explicit:
            raise RuntimeError("no local network address found")
        return route or local_route(port)
    if mode == "tailscale":
        route = tailscale_route(port, tailscale_ip())
        if route is None and explicit:
            raise RuntimeError("Tailscale isn't running here (`tailscale ip -4` found nothing)")
        return route or local_route(port)
    if mode not in MODES:
        raise ValueError(f"unknown mode {mode!r}; choose from {', '.join(MODES)}")
    return local_route(port)


def hint(port: int) -> str:
    """What to try when the chosen route is local but there is no browser here."""
    return ("Couldn't make this reachable from a phone automatically. Options:\n"
            f"  ssh -L {port}:localhost:{port} <this-host>   then open the link on your laptop\n"
            "  install Tailscale (private) or cloudflared, then run `promptlings gui` again")
