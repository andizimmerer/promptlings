import io
import subprocess
import unittest
from unittest import mock

from promptlings import remote


class FakeProc:
    def __init__(self, lines):
        self.stdout = io.StringIO("".join(lines))
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0


class RemoteTest(unittest.TestCase):
    def test_desktop_auto_is_local(self):
        route = remote.choose("auto", 5000, env={"DISPLAY": ":0"})
        self.assertEqual(route.kind, "local")
        self.assertEqual(route.url("tok"), "http://127.0.0.1:5000/#t=tok")
        self.assertIn("localhost:5000", route.allowed_hosts)

    def test_codespaces(self):
        env = {"CODESPACES": "true", "CODESPACE_NAME": "fluffy-space-abc",
               "GITHUB_CODESPACES_PORT_FORWARDING_DOMAIN": "app.github.dev", "SSH_CONNECTION": "x"}
        route = remote.choose("auto", 5000, env=env)
        self.assertEqual(route.kind, "codespaces")
        self.assertEqual(route.base_url, "https://fluffy-space-abc-5000.app.github.dev")
        self.assertEqual(route.bind, "127.0.0.1")
        self.assertIn("fluffy-space-abc-5000.app.github.dev", route.allowed_hosts)

    def test_gitpod(self):
        route = remote.cloud_dev_route(8080, {"GITPOD_WORKSPACE_URL": "https://andi-promptlings-x1.ws-eu.gitpod.io"})
        self.assertEqual(route.base_url, "https://8080-andi-promptlings-x1.ws-eu.gitpod.io")

    def test_headless_prefers_tailscale_and_never_lan_or_tunnel(self):
        with mock.patch.object(remote, "tailscale_ip", return_value="100.101.102.103"):
            route = remote.choose("auto", 5000, env={"SSH_CONNECTION": "1 2 3 4"})
        self.assertEqual((route.kind, route.bind), ("tailscale", "100.101.102.103"))
        with mock.patch.object(remote, "tailscale_ip", return_value=None):
            self.assertEqual(remote.choose("auto", 5000, env={"SSH_CONNECTION": "x"}).kind, "local")

    def test_lan(self):
        with mock.patch.object(remote, "lan_ip", return_value="192.168.1.5"):
            route = remote.choose("lan", 5000)
        self.assertEqual((route.bind, route.base_url), ("0.0.0.0", "http://192.168.1.5:5000"))
        self.assertIn("192.168.1.5:5000", route.allowed_hosts)

    def test_tailscale_ip_parsing(self):
        done = subprocess.CompletedProcess([], 0, stdout="100.64.0.7\nfd7a::1\n")
        with mock.patch("shutil.which", return_value="/usr/bin/tailscale"):
            self.assertEqual(remote.tailscale_ip(run=lambda *a, **k: done), "100.64.0.7")

    def test_tunnel_parses_url_and_is_public(self):
        lines = ["Connecting...\n", "abc.lhr.life tunneled with tls termination, https://abc123def.lhr.life\n"]
        with mock.patch("shutil.which", side_effect=lambda t: "/usr/bin/ssh" if t == "ssh" else None):
            route = remote.tunnel_route(5000, popen=lambda *a, **k: FakeProc(lines))
        self.assertEqual(route.base_url, "https://abc123def.lhr.life")
        self.assertFalse(route.private)
        self.assertIn("abc123def.lhr.life", route.allowed_hosts)
        self.assertIn("PUBLIC", route.note)

    def test_tunnel_without_tools(self):
        with mock.patch("shutil.which", return_value=None):
            with self.assertRaises(RuntimeError):
                remote.tunnel_route(5000)

    def test_unknown_mode(self):
        with self.assertRaises(ValueError):
            remote.choose("carrier-pigeon", 5000)


if __name__ == "__main__":
    unittest.main()
