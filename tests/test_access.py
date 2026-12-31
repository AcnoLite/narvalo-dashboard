"""Accès aux données et création du premier compte. Lancer : python -m unittest discover tests"""
import http.client
import json
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import server

PUBLIC = "demo.tunnelmole.net"
DATA_URLS = [
    "/assets/data/dashboard-data.json",
    "/assets/%64ata/dashboard-data.json",
    "/assets//data/dashboard-data.json",
]
if sys.platform == "win32":
    DATA_URLS += [
        "/assets/DATA/dashboard-data.json",
        "/assets/data./dashboard-data.json",
        "/assets/data::$INDEX_ALLOCATION/dashboard-data.json",
    ]


class AccessTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        data = root / "assets" / "data"
        data.mkdir(parents=True)
        (data / "dashboard-data.json").write_text('{"secret": 1}', encoding="utf-8")
        (root / "assets" / "app.js").write_text("ok", encoding="utf-8")
        patch = mock.patch.multiple(server, ROOT=root, ACTIVE_JS=data / "dashboard-data.js",
                                    ACCOUNTS_FILE=root / "data" / "accounts.json", SESSIONS={})
        patch.start()
        self.addCleanup(patch.stop)
        self.httpd = server.DashboardServer(("127.0.0.1", 0), server.DashboardHandler)
        self.addCleanup(self.httpd.server_close)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.addCleanup(self.httpd.shutdown)

    def request(self, method, path, host="localhost", body=None, cookie=None):
        headers = {"Host": host}
        if cookie:
            headers["Cookie"] = cookie
        conn = http.client.HTTPConnection("127.0.0.1", self.httpd.server_port, timeout=10)
        self.addCleanup(conn.close)
        conn.request(method, path, json.dumps(body) if body else None, headers)
        res = conn.getresponse()
        return res.status, res.read(), (res.getheader("Set-Cookie") or "").split(";")[0]

    def register(self, name, host="localhost"):
        return self.request("POST", "/api/auth/register", host, {"username": name, "password": "test"})

    def test_data_requires_login(self):
        for host in ("localhost", PUBLIC):
            for method in ("GET", "HEAD"):
                for url in DATA_URLS:
                    with self.subTest(host=host, method=method, url=url):
                        self.assertEqual(self.request(method, url, host)[0], 404)

    def test_data_served_after_login(self):
        cookie = self.register("admin")[2]
        for host in ("localhost", PUBLIC):
            status, body, _ = self.request("GET", DATA_URLS[0], host, cookie=cookie)
            self.assertEqual((status, body), (200, b'{"secret": 1}'))

    def test_other_assets_stay_public(self):
        self.assertEqual(self.request("GET", "/assets/app.js", PUBLIC)[0], 200)

    def test_first_account_only_from_local_machine(self):
        self.assertEqual(self.register("visiteur", PUBLIC)[0], 403)
        self.assertEqual(server.load_accounts()["users"], [])

        status, body, _ = self.register("admin")
        self.assertEqual((status, json.loads(body)["user"]["role"]), (200, "app_admin"))
        status, body, _ = self.register("visiteur", PUBLIC)
        self.assertEqual((status, json.loads(body)["user"]["role"]), (200, "user"))


if __name__ == "__main__":
    unittest.main()
