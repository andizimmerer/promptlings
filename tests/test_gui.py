from __future__ import annotations

import contextlib
import http.client
import io
import json
import os
import shutil
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from promptlings import cli, cli_arena, remote, state, usage
from promptlings.gui import launcher, server
from promptlings.gui.api import App

TOKEN = "test-token"


class Env:
    """Temp PROMPTLINGS_HOME / CLAUDE_CONFIG_DIR / CODEX_HOME for one test."""

    def __init__(self, test: unittest.TestCase):
        self.tmp = Path(tempfile.mkdtemp())
        test.addCleanup(shutil.rmtree, self.tmp, True)
        self.vars = {"PROMPTLINGS_HOME": str(self.tmp / "home"), "CLAUDE_CONFIG_DIR": str(self.tmp / "claude"),
                     "CODEX_HOME": str(self.tmp / "codex"), "PROMPTLINGS_SYNC_INTERVAL": "999999"}
        patcher = mock.patch.dict(os.environ, self.vars)
        patcher.start()
        test.addCleanup(patcher.stop)

    @contextlib.contextmanager
    def as_home(self, name: str):
        with mock.patch.dict(os.environ, {"PROMPTLINGS_HOME": str(self.tmp / name)}):
            yield


class ServerCase(unittest.TestCase):
    route = None

    def setUp(self):
        self.env = Env(self)
        self.srv = server.make_server(0, token=TOKEN, app=App(autosync_enabled=False))
        if self.route is not None:
            server.set_route(self.srv, self.route)
        self.port = self.srv.server_address[1]
        thread = threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def request(self, method: str, path: str, body: object = None, token: str | None = TOKEN,
                host: str | None = None, origin: str | None = None) -> tuple[int, dict, object]:
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        headers = {"Host": host or f"127.0.0.1:{self.port}"}
        if token is not None:
            headers["X-Promptlings-Token"] = token
        if origin is not None:
            headers["Origin"] = origin
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        conn.request(method, path, body=data, headers=headers)
        res = conn.getresponse()
        raw = res.read()
        conn.close()
        ctype = res.getheader("Content-Type", "")
        payload = json.loads(raw) if ctype.startswith("application/json") else raw.decode("utf-8", "replace")
        return res.status, dict(res.getheaders()), payload

    def get(self, path: str):
        status, _, data = self.request("GET", path)
        self.assertEqual(status, 200, data)
        return data

    def post(self, path: str, body: dict | None = None, status: int = 200):
        got, _, data = self.request("POST", path, body or {})
        self.assertEqual(got, status, data)
        return data


class SecurityTest(ServerCase):
    def test_token_required(self):
        self.assertEqual(self.request("GET", "/api/summary", token=None)[0], 403)
        self.assertEqual(self.request("GET", "/api/summary", token="nope")[0], 403)
        self.assertEqual(self.request("POST", "/api/seal", {}, token=None)[0], 403)
        self.assertEqual(self.request("GET", "/replay/wild-00000000")[0], 403)
        self.assertEqual(self.request("GET", "/replay/wild-00000000?t=nope")[0], 403)
        self.assertEqual(self.get("/api/ping")["pid"], os.getpid())

    def test_bad_host_rejected(self):
        for host in ("evil.example:80", f"127.0.0.1.evil.example:{self.port}", "127.0.0.1"):
            self.assertEqual(self.request("GET", "/api/summary", host=host)[0], 403, host)
        self.assertEqual(self.request("GET", "/", host="attacker.test")[0], 403)
        self.assertEqual(self.request("GET", "/api/summary", host=f"localhost:{self.port}")[0], 200)

    def test_foreign_origin_post_rejected(self):
        status, _, data = self.request("POST", "/api/hatch", {"species": "emberkit", "name": "X"},
                                       origin="http://evil.example")
        self.assertEqual(status, 403)
        self.assertIsNone(state.load())
        ok = self.request("POST", "/api/hatch", {"species": "emberkit", "name": "X"},
                          origin=f"http://127.0.0.1:{self.port}")
        self.assertEqual(ok[0], 200, ok[2])

    def test_static_files_and_traversal(self):
        status, headers, page = self.request("GET", "/", token=None)
        self.assertEqual(status, 200)
        self.assertIn("app.js", page)
        self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
        status, headers, _ = self.request("GET", "/static/app.js", token=None)
        self.assertEqual((status, headers["Content-Type"].split(";")[0]), (200, "text/javascript"))
        for path in ("/static/../server.py", "/static/%2e%2e/api.py", "/static/..%2fapi.py", "/../pyproject.toml",
                     "/static/", "/static/APP.JS", "/server.py", "/static/missing.js"):
            self.assertEqual(self.request("GET", path, token=None)[0], 404, path)

    def test_unknown_endpoint_and_bad_body(self):
        self.assertEqual(self.request("GET", "/api/nope")[0], 404)
        self.assertEqual(self.request("GET", "/api/hatch")[0], 405)
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        conn.request("POST", "/api/hatch", body=b"{not json", headers={
            "Host": f"127.0.0.1:{self.port}", "X-Promptlings-Token": TOKEN})
        self.assertEqual(conn.getresponse().status, 400)
        conn.close()


class RouteTest(ServerCase):
    route = remote.Route("tunnel", "https://abc.lhr.life", allowed_hosts=["abc.lhr.life"], private=False)

    def test_only_route_hosts_and_origins(self):
        self.assertEqual(self.request("GET", "/api/summary", host="ABC.lhr.life")[0], 200)
        self.assertEqual(self.request("GET", "/api/summary")[0], 403)  # 127.0.0.1 not in this route
        self.assertEqual(self.request("GET", "/api/summary", host="xyz.lhr.life")[0], 403)
        body = {"species": "pebblop", "name": "Rocky"}
        self.assertEqual(self.request("POST", "/api/hatch", body, host="abc.lhr.life",
                                      origin="https://evil.lhr.life")[0], 403)
        self.assertEqual(self.request("POST", "/api/hatch", body, host="abc.lhr.life",
                                      origin="https://abc.lhr.life")[0], 200)


class PaintTest(ServerCase):
    def test_auto_paint_endpoint(self):
        self.post("/api/hatch", {"species": "drizzlet", "name": "Ripple"})
        body = {"description": "blue with a red lightning scar", "paint": {"1,1": "#123456"}}
        with mock.patch("promptlings.painter.backend", return_value=None):
            self.post("/api/paint", body, status=501)
        calls = []

        def fake(look, details, tool):
            calls.append((look, details, tool))
            return {"19,10": "#ff0000", "18,11": None}
        with mock.patch("promptlings.painter.backend", return_value="claude"), \
                mock.patch("promptlings.painter.paint", side_effect=fake):
            res = self.post("/api/paint", body)
            self.assertEqual(res["paint"], {"19,10": "#ff0000"})
            self.assertIn("scar", res["details"])
            self.assertNotIn("1,1", calls[0][0]["paint"])  # paints on the clean sprite
            self.assertEqual(self.post("/api/paint", {"description": "blue"})["paint"], {})  # nothing left over
        self.assertIn("painter", self.get("/api/species")["options"])


class PhoneTest(ServerCase):
    def test_phone_qr(self):
        self.assertFalse(self.get("/api/phone")["available"])  # not attached to a route yet
        app = self.srv.RequestHandlerClass.app
        app.phone = {"url": "http://192.168.1.5:5000/#t=x", "kind": "lan", "private": True, "note": "same Wi-Fi"}
        info = self.get("/api/phone")
        self.assertTrue(info["available"])
        self.assertIn("<svg", info["svg"])
        app.phone = dict(app.phone, kind="local")
        self.assertFalse(self.get("/api/phone")["available"])


class FlowTest(ServerCase):
    def seed_usage(self):
        usage.save_ledger({"version": 1, "files": {}, "last_scan": {}, "days": {
            time.strftime("%Y-%m-%d"): {"claude-opus-4-5": {"input": 9_000_000, "output": 120_000,
                                                            "cache_read": 5_000_000, "messages": 400}}}})

    def test_species_and_empty_summary(self):
        sp = self.get("/api/species")
        self.assertEqual(len(sp["starters"]), 6)
        first = sp["starters"][0]
        self.assertTrue({"id", "name", "element", "blurb", "base", "sprite", "names"} <= set(first))
        self.assertEqual(len(first["sprite"]["frames"]), 4)
        self.assertEqual(len(first["sprite"]["frames"][0]), 32)
        self.assertIn("tophat", sp["options"]["accessories"])
        summary = self.get("/api/summary")
        self.assertIsNone(summary["creature"])
        self.assertFalse(summary["arena"]["configured"])

    def test_onboarding_flow(self):
        self.seed_usage()
        c = self.post("/api/hatch", {"species": "drizzlet", "name": "Bubbles"})
        self.assertFalse(c["sealed"])
        self.assertGreater(c["level"], 1)  # nest egg

        before = state.state_path().read_bytes()
        prev = self.post("/api/preview", {"reset": True, "description": "purple with a top hat and a red lightning scar",
                                          "paint": {"3,4": "#ff0000", "5,5": None}})
        self.assertEqual(state.state_path().read_bytes(), before)  # no side effects
        self.assertIn("tophat", prev["appearance"]["accessories"])
        self.assertIn("lightning scar", prev["leftover"])
        self.assertEqual(prev["paint_count"], 2)
        self.assertEqual(self.post("/api/preview", {"appearance": {"species": "gustail"}})["sprite"]["frames"][0][0],
                         "." * 32)
        self.post("/api/preview", {"paint": {"99,1": "#ffffff"}}, status=400)
        self.post("/api/preview", {"paint": {"1,1": "red"}}, status=400)

        res = self.post("/api/customize", {"reset": True, "description": "purple with a top hat", "eyes": "sleepy",
                                           "remove": ["tophat"], "add": ["scarf"], "paint": {"3,4": "#ff0000"}})
        self.assertEqual(res["appearance"]["accessories"], ["scarf"])
        st = state.load()
        self.assertEqual(st["paint"], {"3,4": "#ff0000"})
        self.assertEqual(st["eyes"], "sleepy")
        self.assertEqual(state.appearance(st)["palette"]["primary"], "#8e5cd9")

        self.post("/api/hatch", {"species": "nope", "name": "X"}, status=400)
        sealed = self.post("/api/seal")
        self.assertTrue(sealed["sealed"])
        status, _, err = self.request("POST", "/api/customize", {"description": "green"})
        self.assertEqual(status, 400)
        self.assertIn("final", err["error"])
        self.post("/api/hatch", {"species": "emberkit", "name": "Again"}, status=409)

        summary = self.get("/api/summary")
        c = summary["creature"]
        for key in ("name", "level", "xp", "xp_next", "stats", "record", "loadout", "appearance", "sprite",
                    "next_unlock", "sealed"):
            self.assertIn(key, c)
        self.assertTrue(any("locked in" in n["text"] for n in summary["news"]))

    def test_tree_usage_loadout_wild_replay(self):
        self.seed_usage()
        self.post("/api/hatch", {"species": "emberkit", "name": "Blaze"})
        self.post("/api/seal")
        tree = self.get("/api/tree")
        self.assertEqual(len(tree["nodes"]), 13)
        node = next(n for n in tree["nodes"] if n["requirements"])
        self.assertIn("/", node["requirements"][0][0]["text"])
        secret = next(n for n in tree["nodes"] if n["secret"])
        if not secret["unlocked"]:
            self.assertEqual(secret["name"], "???")
            self.assertEqual(secret["requirements"], [])
        self.assertTrue(tree["loadout"])

        use = self.get("/api/usage?days=7")
        self.assertEqual(len(use["series"]), 7)
        self.assertEqual(use["models"], ["claude-opus-4-5"])
        self.assertEqual(use["totals"]["claude-opus-4-5"]["output"], 120_000)
        self.assertEqual(self.request("GET", "/api/usage?days=x")[0], 400)

        actives = [n["id"] for n in tree["nodes"] if n["unlocked"] and n["active"]]
        self.assertEqual(self.post("/api/loadout", {"ids": actives[:1]})["loadout"], actives[:1])
        self.post("/api/loadout", {"ids": ["emberkit.inferno_nope"]}, status=400)

        fight = self.post("/api/wild", {})
        self.assertRegex(fight["id"], r"^wild-[0-9a-f]{8}$")
        battles = self.get("/api/battles")["battles"]
        self.assertEqual(battles[0]["id"], fight["id"])
        status, headers, page = self.request("GET", f"/replay/{fight['id']}?t={TOKEN}", token=None)
        self.assertEqual(status, 200)
        self.assertIn("<canvas", page)
        self.assertIn("frame-ancestors 'self'", headers["Content-Security-Policy"])
        for bad in ("wild-zzzzzzzz", "..%2fstate", "wild-00000000"):
            self.assertIn(self.request("GET", f"/replay/{bad}?t={TOKEN}")[0], (400, 404), bad)

        self.post("/api/reset")
        self.assertIsNone(self.get("/api/summary")["creature"])

    def test_arena_setup_challenge_accept(self):
        shared = self.env.tmp / "shared"
        with self.env.as_home("mira"):  # a coworker joins first
            state.seal(state.hatch("pebblop", "Boulder", handle="mira"))
            cli_arena.setup(folder=str(shared), handle="mira")
            cli_arena.sync(usage.scan())
        self.post("/api/hatch", {"species": "emberkit", "name": "Blaze"})
        self.post("/api/seal")
        self.assertFalse(self.get("/api/arena")["configured"])
        self.post("/api/arena/setup", {"git": "x", "dir": str(shared), "handle": "andi"}, status=400)
        view = self.post("/api/arena/setup", {"dir": str(shared), "handle": "andi"})
        self.assertTrue(view["configured"])
        self.post("/api/arena/sync")
        view = self.get("/api/arena")
        self.assertEqual({t["handle"] for t in view["trainers"]}, {"andi", "mira"})
        mira = next(t for t in view["trainers"] if t["handle"] == "mira")
        self.assertEqual((mira["species_name"], mira["me"]), ("Pebblop", False))
        self.assertIn("frames", mira["sprite"])

        with self.env.as_home("mira"):
            cli_arena.challenge(usage.scan(), "andi", "rocks rule")
        summary = self.get("/api/summary")
        self.assertEqual(len(summary["arena"]["incoming"]), 1)
        incoming = summary["arena"]["incoming"][0]
        self.assertEqual((incoming["from"], incoming["message"]), ("mira", "rocks rule"))
        self.post("/api/accept", {"id": incoming["id"]})
        self.assertEqual(self.get("/api/summary")["arena"]["incoming"], [])
        self.post("/api/decline", {"id": incoming["id"]}, status=400)
        self.assertEqual(self.post("/api/challenge", {"handle": "mira", "message": "again"}, status=400)["error"],
                         "you already have an open challenge with mira")


class LauncherTest(unittest.TestCase):
    def setUp(self):
        self.env = Env(self)

    def test_idle_watch(self):
        clock = [0.0]
        stopped = []
        watch = launcher.IdleWatch(lambda: clock[0], lambda: stopped.append(True), timeout=10)
        self.assertFalse(watch.check())
        clock[0] = 10.5
        self.assertTrue(watch.check())
        self.assertTrue(watch.check())
        self.assertEqual(stopped, [True])

    def test_serve_wiring_idle_exit_and_route_close(self):
        route = mock.Mock(spec=remote.Route, kind="lan", private=True, note="same Wi-Fi",
                          allowed_hosts=["192.168.1.5:1"], base_url="http://192.168.1.5:1")
        route.url.side_effect = lambda token: f"http://192.168.1.5:1/#t={token}"
        seen = {}

        def ready(info):
            seen.update(info)
            seen["file"] = json.loads(launcher.info_path().read_text())

        with mock.patch.object(remote, "plan", return_value=("lan", "127.0.0.1")) as plan, \
                mock.patch.object(remote, "choose", return_value=route) as choose:
            with contextlib.redirect_stdout(io.StringIO()):
                code = launcher.serve("lan", 0, explicit=True, idle_timeout=0.3, on_ready=ready)
        self.assertEqual(code, 0)
        plan.assert_called_once_with("lan")
        self.assertTrue(choose.call_args.kwargs["explicit"])
        self.assertEqual(choose.call_args.args[0], "lan")
        route.close.assert_called_once()
        self.assertEqual(seen["file"]["kind"], "lan")
        self.assertTrue(seen["local_url"].startswith("http://127.0.0.1:"))
        self.assertFalse(launcher.info_path().exists())

    def test_announce_qr_for_remote_routes(self):
        info = {"url": "http://192.168.1.5:5000/#t=abc", "local_url": "http://127.0.0.1:5000/#t=abc",
                "port": 5000, "kind": "lan", "private": True, "note": "same network only"}
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(launcher.remote, "headless", return_value=True):
            launcher.announce(info)
        self.assertIn("same network only", out.getvalue())
        self.assertIn("█", out.getvalue())  # the QR code
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(launcher.remote, "headless", return_value=True):
            launcher.announce(dict(info, kind="local", url=info["local_url"]))
        self.assertNotIn("█", out.getvalue())
        self.assertIn("ssh -L 5000:localhost:5000", out.getvalue())

    def test_detached_start_reuse_stop(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(launcher.main("local", open_browser=False, as_json=True), 0)
        info = json.loads(out.getvalue())
        self.addCleanup(launcher.stop)
        self.assertEqual(json.loads(launcher.info_path().read_text())["pid"], info["pid"])
        self.assertNotEqual(info["pid"], os.getpid())
        self.assertTrue(launcher.ping(info))
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            launcher.main("local", open_browser=False, as_json=True)
        self.assertEqual(json.loads(out.getvalue())["pid"], info["pid"])  # reused
        self.assertTrue(launcher.stop())
        self.assertFalse(launcher.info_path().exists())
        self.assertFalse(launcher.ping(info))
        self.assertFalse(launcher.stop())

    def test_cli_parser(self):
        args = cli.build_parser().parse_args(["gui", "--lan", "--port", "9000", "--no-open"])
        self.assertEqual((args.share, args.port, args.no_open, args.foreground), ("lan", 9000, True, False))
        self.assertEqual(cli.build_parser().parse_args(["gui"]).share, "auto")


if __name__ == "__main__":
    unittest.main()
