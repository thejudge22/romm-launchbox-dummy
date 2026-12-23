import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from test_romm_launchbox_dummy import _write_sample_zip


class TestWebUI(unittest.TestCase):
    def _request(self, url: str, method: str = "GET", payload: dict | None = None):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json"} if data is not None else {}
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_api_platforms_and_generate_and_validation(self):
        from web_ui import create_server

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = _write_sample_zip(tmp_path / "Metadata.zip")
            out_dir = tmp_path / "out"

            server = create_server(
                host="127.0.0.1",
                port=0,
                cache_path=zpath,
                default_out=out_dir,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"

                # 1. GET /api/platforms
                status, body = self._request(f"{base}/api/platforms")
                self.assertEqual(status, 200)
                self.assertTrue(body["cache_exists"])
                self.assertEqual(body["default_out"], str(out_dir.resolve()))
                names = [p["name"] for p in body["platforms"]]
                self.assertIn("Sega Dreamcast", names)
                dc_item = next(p for p in body["platforms"] if p["name"] == "Sega Dreamcast")
                self.assertEqual(dc_item["slug"], "dc")
                self.assertTrue(dc_item["mapped"])

                # 2. POST /api/generate (dry_run=True)
                status, body = self._request(
                    f"{base}/api/generate",
                    method="POST",
                    payload={
                        "platforms": ["Sega Dreamcast"],
                        "out_dir": str(out_dir),
                        "ext": ".dummy",
                        "release_types": None,
                        "dry_run": True,
                    },
                )
                self.assertEqual(status, 200)
                self.assertTrue(body["ok"])
                self.assertEqual(body["total_created"], 5)
                self.assertFalse((out_dir / "dc").exists())

                # 3. POST /api/generate (real write)
                status, body = self._request(
                    f"{base}/api/generate",
                    method="POST",
                    payload={
                        "platforms": ["Sega Dreamcast"],
                        "out_dir": str(out_dir),
                        "ext": ".dummy",
                        "release_types": None,
                        "dry_run": False,
                    },
                )
                self.assertEqual(status, 200)
                self.assertEqual(body["total_created"], 5)
                self.assertEqual(len(list((out_dir / "dc").iterdir())), 5)

                # 4. Rejects archive extension
                status, body = self._request(
                    f"{base}/api/generate",
                    method="POST",
                    payload={
                        "platforms": ["Sega Dreamcast"],
                        "out_dir": str(out_dir),
                        "ext": ".zip",
                        "dry_run": True,
                    },
                )
                self.assertEqual(status, 400)
                self.assertFalse(body["ok"])

                # 5. Rejects empty platforms list
                status, body = self._request(
                    f"{base}/api/generate",
                    method="POST",
                    payload={"platforms": [], "out_dir": str(out_dir)},
                )
                self.assertEqual(status, 400)
            finally:
                server.shutdown()
                server.server_close()

    def test_api_platforms_uncached_and_refresh(self):
        from web_ui import create_server

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            zpath = tmp_path / "Metadata.zip"
            out_dir = tmp_path / "out"

            server = create_server(
                host="127.0.0.1",
                port=0,
                cache_path=zpath,
                default_out=out_dir,
            )
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                status, body = self._request(f"{base}/api/platforms")
                self.assertEqual(status, 200)
                self.assertFalse(body["cache_exists"])
                self.assertEqual(body["platforms"], [])

                def fake_ensure(cache_path, refresh=False, **_kwargs):
                    return _write_sample_zip(cache_path)

                with mock.patch("web_ui.ensure_metadata_zip", side_effect=fake_ensure):
                    status, body = self._request(f"{base}/api/refresh", method="POST", payload={})
                self.assertEqual(status, 200)
                self.assertTrue(body["cache_exists"])
                self.assertGreaterEqual(len(body["platforms"]), 3)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
