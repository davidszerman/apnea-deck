"""Server tests. Run with: python -m unittest discover tests"""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

SERVER = Path(__file__).resolve().parent.parent / "app" / "server.py"
HEADER = {"X-Apnea-Deck": "1"}


class ServerTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.open = urllib.request.build_opener(urllib.request.ProxyHandler({})).open
        env = {**os.environ, "APNEA_DECK_DATA": self.folder.name, "APNEA_DECK_PORT": str(port)}
        process = subprocess.Popen([sys.executable, "-B", str(SERVER)], env=env, stdout=subprocess.DEVNULL)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        for _ in range(50):
            try:
                self.open(self.url + "/health").close()
                return
            except urllib.error.URLError:
                time.sleep(0.1)
        self.fail("The server did not start")

    def request(self, method, path, body=None, headers=HEADER):
        data = json.dumps(body).encode() if isinstance(body, (dict, list)) else body
        try:
            with self.open(urllib.request.Request(self.url + path, data=data, method=method, headers=headers)) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as error:
            with error:
                return error.code, error.read()

    def stored(self):
        return json.loads(self.request("GET", "/api")[1])

    def test_files(self):
        for path in ("/", "/sw.js", "/manifest.webmanifest", "/icon.svg"):
            self.assertEqual(self.request("GET", path)[0], 200, path)
        for path in ("/server.py", "/../server.py", "/apnea-deck.db"):
            self.assertEqual(self.request("GET", path)[0], 404, path)

    def test_create_update_delete(self):
        self.assertEqual(self.request("PUT", "/api/seances/a", {"id": "a", "titre": "One"})[0], 200)
        self.assertEqual(self.request("PUT", "/api/seances/a", {"id": "a", "titre": "Two"})[0], 200)
        self.assertEqual(self.stored()["seances"], [{"id": "a", "titre": "Two"}])
        self.assertEqual(self.request("DELETE", "/api/seances/a")[0], 200)
        self.assertEqual(self.stored()["seances"], [])
        self.assertEqual(self.stored()["supprimes"], ["seances/a"])

    def test_refusals(self):
        item = {"id": "a"}
        self.assertEqual(self.request("PUT", "/api/seances/a", item, {})[0], 403)
        self.assertEqual(self.request("PUT", "/api/other/a", item)[0], 403)
        self.assertEqual(self.request("PUT", "/api/seances/b", item)[0], 400)
        self.assertEqual(self.request("PUT", "/api/seances/a", [1])[0], 400)
        self.assertEqual(self.request("PUT", "/api/seances/a", b"{")[0], 400)
        self.assertEqual(self.stored()["seances"], [])


if __name__ == "__main__":
    unittest.main()
