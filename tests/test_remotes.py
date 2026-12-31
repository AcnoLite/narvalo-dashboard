"""Données reçues d'un dashboard distant (côté invité)."""
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

from harness import ServerCase, server

RID = "0123456789ab"
OTHER = "ba9876543210"


class RemoteCase(ServerCase):
    def setUp(self):
        super().setUp()
        server.save_remotes([
            {"id": RID, "url": "http://remote.test", "code": "NARV-1", "follow": True},
            {"id": OTHER, "url": "http://other.test", "code": "NARV-2", "follow": False},
        ])
        self.meta = {"ok": True, "owner": "Alice", "latest": "s2",
                     "saves": [{"name": "s1", "playHours": 1}, {"name": "s2", "playHours": 2}]}
        self.body = b'{"meta": {"saveName": "</script>"}}'
        self.patch(_http_json=lambda *a: self.meta, _http_bytes=lambda *a: self.body)

    def remote(self, rid=RID):
        return next(r for r in server.load_remotes() if r["id"] == rid)

    def dirs(self):
        """Dossiers de sauvegardes, sans l'archive créée par ensure_index."""
        return sorted(d.name for d in server.SAVES_DIR.iterdir() if d.is_dir() and d.name != "original")


class SnapshotTest(RemoteCase):
    def test_only_json_object_is_written(self):
        sid = server._remote_sid(RID, "s2")
        for body in (b'{};alert(1)', b'[1]', b'{"a": 1', b'\xff'):
            self.body = body
            self.assertFalse(server.fetch_remote_snapshot(self.remote(), "s2", sid), body)
        self.assertEqual(self.dirs(), [])
        self.body = b'{"a": "</script>"}'
        self.assertTrue(server.fetch_remote_snapshot(self.remote(), "s2", sid))
        js = (server.snapshot_dir(sid) / "dashboard-data.js").read_text(encoding="utf-8")
        self.assertEqual(js, 'window.DASHBOARD_DATA = {"a":"<\\/script>"};\n')

    def test_old_snapshot_js_is_never_copied(self):
        for sid in (server._remote_sid(RID, "s1"), "original"):
            d = server.snapshot_dir(sid)
            d.mkdir()
            (d / "dashboard-data.js").write_text("alert(1)", encoding="utf-8")
            (d / "dashboard-data.json").write_text('{"a": 1}', encoding="utf-8")
            server.activate_snapshot(sid)
            self.assertEqual(server.ACTIVE_JS.read_text(encoding="utf-8"), 'window.DASHBOARD_DATA = {"a":1};\n')

    def test_unreadable_remote_snapshot_is_dropped(self):
        d = server.snapshot_dir(server._remote_sid(RID, "s1"))
        d.mkdir()
        for name in ("dashboard-data.js", "dashboard-data.json"):
            (d / name).write_text("{};alert(1)", encoding="utf-8")
        with self.assertRaises(FileNotFoundError):
            server.activate_snapshot(d.name)
        self.assertFalse(d.exists())

    def test_active_js_is_rebuilt_at_startup(self):
        server.ACTIVE_JS.write_text("alert(1)", encoding="utf-8")
        server.rebuild_active_js()
        self.assertEqual(server.ACTIVE_JS.read_text(encoding="utf-8"), 'window.DASHBOARD_DATA = {"secret":1};\n')
        server.ACTIVE_JSON.write_text("{};alert(1)", encoding="utf-8")
        server.rebuild_active_js()
        self.assertFalse(server.ACTIVE_JS.exists() or server.ACTIVE_JSON.exists())


class SyncTest(RemoteCase):
    def test_sync_activates_latest_and_reactivates_when_active_data_is_missing(self):
        self.assertTrue(server.sync_remote(self.remote()))
        self.assertEqual(self.dirs(), [server._remote_sid(RID, "s2")])
        self.assertFalse(server.sync_remote(self.remote()))
        server.ACTIVE_JSON.unlink()
        self.assertTrue(server.sync_remote(self.remote()))

    def test_announced_saves_are_bounded_and_cleaned(self):
        self.meta["saves"] = [None, {"name": 3}, {}] + [{"name": f"n{i}", "playHours": "<b>"} for i in range(2500)]
        self.meta["latest"] = "n2499"
        meta = server._remote_meta("http://remote.test", "NARV-1")
        self.assertEqual((len(meta["saves"]), meta["latest"]), (2000, "n2499"))
        self.assertEqual(meta["saves"][0]["playHours"], 0)
        self.meta["saves"] = [None, {"name": 3}, "x"]
        self.assertEqual(server._remote_meta("http://remote.test", "NARV-1")["saves"], [])

    def test_removal_and_missing_saves_delete_only_own_directories(self):
        other = server.SAVES_DIR / server._remote_sid(OTHER, "s1")
        imported = server.SAVES_DIR / "20260101-000000-abcd"
        other.mkdir()
        imported.mkdir()
        server.sync_remote(self.remote())
        self.meta.update(saves=[{"name": "s3"}], latest="s3")
        server.sync_remote(self.remote())
        self.assertEqual(self.dirs(), sorted([other.name, imported.name, server._remote_sid(RID, "s3")]))
        server.api_remote_action({"id": RID, "action": "remove"})
        self.assertEqual(self.dirs(), sorted([other.name, imported.name]))

    def test_removed_during_sync_changes_nothing(self):
        def data(*_a):
            server.api_remote_action({"id": RID, "action": "remove"})
            return self.body
        before = server.ACTIVE_JSON.read_bytes()
        with mock.patch.object(server, "_http_bytes", data):
            self.assertFalse(server.sync_remote(self.remote()))
        self.assertEqual(self.dirs(), [])
        self.assertFalse(any(e.get("remote") for e in server.read_json(server.INDEX_FILE)["saves"]))
        self.assertEqual(server.ACTIVE_JSON.read_bytes(), before)

    def test_follow_changed_during_sync_is_kept(self):
        def data(*_a):
            items = server.load_remotes()
            for r in items:
                r["follow"] = r["id"] == OTHER
            server.save_remotes(items)
            return self.body
        with mock.patch.object(server, "_http_bytes", data):
            self.assertFalse(server.sync_remote(self.remote()))
        self.assertEqual([self.remote()["follow"], self.remote(OTHER)["follow"]], [False, True])


class HttpLimitsTest(unittest.TestCase):
    def setUp(self):
        self.hits = hits = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                hits.append(self.path)
                if self.path == "/redirect":
                    self.send_response(302)
                    self.send_header("Location", "/target")
                    self.end_headers()
                    return
                try:
                    if self.path == "/slow-headers":
                        for _ in range(40):
                            self.wfile.write(b"H")
                            time.sleep(0.05)
                        return
                    self.send_response(200)
                    self.end_headers()
                    for _ in range(40 if self.path == "/slow" else 1):
                        self.wfile.write(b"x" * 100)
                        time.sleep(0.05 if self.path == "/slow" else 0)
                except OSError:
                    pass

        httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.addCleanup(httpd.server_close)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.shutdown)
        self.url = f"http://127.0.0.1:{httpd.server_port}"

    def test_redirect_size_and_duration(self):
        self.assertEqual(server._http_bytes(self.url + "/ok"), b"x" * 100)
        with self.assertRaises(OSError):
            server._http_bytes(self.url + "/redirect")
        self.assertNotIn("/target", self.hits)
        with self.assertRaises(OSError):
            server._http_bytes(self.url + "/ok", limit=99)
        for path in ("/slow", "/slow-headers"):
            start = time.monotonic()
            with self.assertRaises((OSError, server.http.client.HTTPException)):
                server._http_bytes(self.url + path, duration=0.3)
            self.assertLess(time.monotonic() - start, 1.5)


if __name__ == "__main__":
    unittest.main()
