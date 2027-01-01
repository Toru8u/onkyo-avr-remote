from __future__ import annotations

import http.client
import json
import sys
import tempfile
import threading
import time
import types
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Allow running proxy tests even when onkyo-eiscp is not installed locally
if "eiscp" not in sys.modules:
    fake_eiscp = types.ModuleType("eiscp")
    fake_eiscp.eISCP = object
    sys.modules["eiscp"] = fake_eiscp

import web_server  # noqa: E402


class _FakeWebRadioHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    last_received: dict[str, object] = {}
    received_requests: list[tuple[str, str]] = []

    def log_message(self, format: str, *args) -> None:
        return

    def _send_json(self, status: int, data: object) -> None:
        raw = json.dumps(data).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:
        if self.path == "/api/status":
            self._send_json(200, {"state": "playing", "mode": "playlist", "connected_clients": 1})
            return
        if self.path == "/api/playlists/demo/export-csv":
            csv_body = "\ufeffTitle,Artist,URL\nSong,Band,https://youtu.be/abc\n".encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="demo.csv"')
            self.send_header("Content-Length", str(len(csv_body)))
            self.end_headers()
            self.wfile.write(csv_body)
            return
        if self.path == "/stream.mp3":
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "audio/mpeg")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.end_headers()
            self.wfile.write(b"\xff\xfb" + b"\x00" * 512)
            self.wfile.flush()
            return
        if self.path == "/health":
            self._send_json(200, {"status": "ok", "version": "1.2.0"})
            return
        self._send_json(404, {"detail": "not found"})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length) if length else b""
        self.__class__.last_received = {
            "method": "POST",
            "path": self.path,
            "content_type": self.headers.get("Content-Type"),
            "body": body,
        }
        self.__class__.received_requests.append(("POST", self.path))
        self._send_json(201, {"status": "completed", "tracks_imported": 1})

    def do_PUT(self) -> None:
        length = int(self.headers.get("Content-Length") or "0")
        body = self.rfile.read(length) if length else b""
        self.__class__.last_received = {
            "method": "PUT",
            "path": self.path,
            "body": body,
        }
        self._send_json(200, {"configured": True, "source": "file"})

    def do_DELETE(self) -> None:
        self.__class__.last_received = {"method": "DELETE", "path": self.path}
        self._send_json(200, {"configured": False, "source": "none"})


class TestWebRadioProxy(unittest.TestCase):
    def setUp(self) -> None:
        _FakeWebRadioHandler.received_requests = []
        self.tmpdir = tempfile.TemporaryDirectory()
        self.radio_srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeWebRadioHandler)
        self.radio_port = self.radio_srv.server_address[1]
        self.radio_thread = threading.Thread(target=self.radio_srv.serve_forever, daemon=True)
        self.radio_thread.start()

    def tearDown(self) -> None:
        self.radio_srv.shutdown()
        self.radio_srv.server_close()
        self.tmpdir.cleanup()

    def _start_avr(self, webradio_url: str) -> tuple[web_server.AVRThreadingServer, int]:
        srv = web_server.create_server(
            host="127.0.0.1",
            port=0,
            data_dir=Path(self.tmpdir.name),
            webradio_url=webradio_url,
        )
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        return srv, srv.server_address[1]

    def test_disabled_without_webradio_url(self) -> None:
        srv, port = self._start_avr("")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/api/meta")
            resp = conn.getresponse()
            meta = json.loads(resp.read())
            self.assertEqual(resp.status, 200)
            self.assertFalse(meta["webradio_enabled"])

            conn.request("GET", "/stream.mp3")
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 404)

            conn.request("GET", "/radio/api/status")
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 404)
            conn.close()
        finally:
            srv.shutdown()
            srv.bridge.stop()
            srv.server_close()

    def test_proxy_api_multipart_export_and_stream(self) -> None:
        srv, port = self._start_avr(f"http://127.0.0.1:{self.radio_port}")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)

            # Meta exposes webradio_enabled=True
            conn.request("GET", "/api/meta")
            resp = conn.getresponse()
            meta = json.loads(resp.read())
            self.assertTrue(meta["webradio_enabled"])

            # GET /radio/api/status
            conn.request("GET", "/radio/api/status")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertEqual(json.loads(resp.read())["state"], "playing")

            # GET /radio/health
            conn.request("GET", "/radio/health")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertEqual(json.loads(resp.read())["status"], "ok")

            # PUT & DELETE /radio/api/settings/youtube-api-key
            conn.request(
                "PUT",
                "/radio/api/settings/youtube-api-key",
                body=json.dumps({"api_key": "abc"}),
                headers={"Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertEqual(_FakeWebRadioHandler.last_received["method"], "PUT")
            self.assertEqual(_FakeWebRadioHandler.last_received["path"], "/api/settings/youtube-api-key")
            resp.read()

            conn.request("DELETE", "/radio/api/settings/youtube-api-key")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertEqual(_FakeWebRadioHandler.last_received["method"], "DELETE")
            resp.read()

            # Multipart POST /radio/api/playlists/import-csv
            boundary = "----TestBoundary"
            multipart = (
                f"--{boundary}\r\n"
                'Content-Disposition: form-data; name="file"; filename="test.csv"\r\n'
                "Content-Type: text/csv\r\n\r\n"
                "Title,Artist,URL\nSong,Band,https://youtu.be/abc\n\r\n"
                f"--{boundary}--\r\n"
            ).encode("utf-8")
            conn.request(
                "POST",
                "/radio/api/playlists/import-csv",
                body=multipart,
                headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            )
            resp = conn.getresponse()
            self.assertEqual(resp.status, 201)
            self.assertIn(f"boundary={boundary}", str(_FakeWebRadioHandler.last_received["content_type"]))
            resp.read()

            # CSV export preserves Content-Disposition
            conn.request("GET", "/radio/api/playlists/demo/export-csv")
            resp = conn.getresponse()
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.getheader("Content-Disposition"), 'attachment; filename="demo.csv"')
            self.assertIn("Song,Band", resp.read().decode("utf-8-sig"))
            conn.close()

            # Unbuffered MP3 stream without icy-metaint or Content-Length
            sconn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            sconn.request("GET", "/stream.mp3", headers={"Icy-MetaData": "1"})
            sresp = sconn.getresponse()
            self.assertEqual(sresp.status, 200)
            self.assertEqual(sresp.getheader("Content-Type"), "audio/mpeg")
            self.assertEqual(sresp.getheader("Cache-Control"), "no-cache, no-store")
            self.assertIsNone(sresp.getheader("Icy-MetaInt"))
            self.assertIsNone(sresp.getheader("Content-Length"))
            chunk = sresp.read()
            self.assertTrue(chunk.startswith(b"\xff\xfb"))
            sconn.close()

            # Web UI contains optional Radio tab hooks
            uconn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            uconn.request("GET", "/")
            uresp = uconn.getresponse()
            html = uresp.read().decode("utf-8")
            self.assertIn("nav-radio", html)
            self.assertIn("webradio_enabled", html)
            uconn.close()
        finally:
            srv.shutdown()
            srv.bridge.stop()
            srv.server_close()

    def test_unreachable_webradio_returns_502(self) -> None:
        # Reserve and immediately close a port so connections fail fast
        dead = ThreadingHTTPServer(("127.0.0.1", 0), _FakeWebRadioHandler)
        dead_port = dead.server_address[1]
        dead.server_close()

        srv, port = self._start_avr(f"http://127.0.0.1:{dead_port}")
        try:
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/radio/api/status")
            resp = conn.getresponse()
            resp.read()
            self.assertEqual(resp.status, 502)
            conn.close()
        finally:
            srv.shutdown()
            srv.bridge.stop()
            srv.server_close()


class TestPowerOffStopsWebRadio(unittest.TestCase):
    def setUp(self) -> None:
        _FakeWebRadioHandler.received_requests = []
        self.tmpdir = tempfile.TemporaryDirectory()
        self.radio_srv = ThreadingHTTPServer(("127.0.0.1", 0), _FakeWebRadioHandler)
        self.radio_port = self.radio_srv.server_address[1]
        self.radio_thread = threading.Thread(target=self.radio_srv.serve_forever, daemon=True)
        self.radio_thread.start()

    def tearDown(self) -> None:
        self.radio_srv.shutdown()
        self.radio_srv.server_close()
        self.tmpdir.cleanup()

    def _wait_for_stops(self, expected: int, timeout: float = 1.5) -> int:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            count = _FakeWebRadioHandler.received_requests.count(("POST", "/api/playback/stop"))
            if count >= expected:
                return count
            time.sleep(0.02)
        return _FakeWebRadioHandler.received_requests.count(("POST", "/api/playback/stop"))

    def _make_bridge(self, *, stop_on_power_off: bool = True) -> web_server.ReceiverBridge:
        bridge = web_server.ReceiverBridge(
            Path(self.tmpdir.name),
            webradio_url=f"http://127.0.0.1:{self.radio_port}",
            stop_webradio_on_power_off=stop_on_power_off,
        )
        bridge.receiver_ip = "192.0.2.10"
        return bridge

    def test_is_net_source(self) -> None:
        for val in ("network", "net", "network,net", "2b", "NET"):
            self.assertTrue(web_server._is_net_source(val), msg=f"expected True for {val!r}")
        for val in ("tv/cd", "bd", "game", None, ""):
            self.assertFalse(web_server._is_net_source(val), msg=f"expected False for {val!r}")

    def test_unsolicited_power_off_from_net_stops_webradio(self) -> None:
        bridge = self._make_bridge()
        bridge._state.update({"online": True, "power": True, "source": "network"})
        bridge._apply_unsolicited("system-power", False)
        self.assertEqual(self._wait_for_stops(1), 1)

        # Duplicate PWR00 must not fire again
        bridge._apply_unsolicited("system-power", False)
        time.sleep(0.15)
        self.assertEqual(_FakeWebRadioHandler.received_requests.count(("POST", "/api/playback/stop")), 1)

        # Also works for comma-separated alias like 'network,net'
        bridge._state.update({"online": True, "power": True, "source": "network,net"})
        bridge._apply_unsolicited("system-power", False)
        self.assertEqual(self._wait_for_stops(2), 2)

    def test_refresh_status_power_off_from_2b_stops_once(self) -> None:
        bridge = self._make_bridge()
        bridge._state.update({"online": True, "power": True, "source": "2b"})

        class _FakeCtrl:
            def get_status(self) -> dict:
                return {"online": True, "power": False, "source": None}

        bridge.controller = _FakeCtrl()  # type: ignore[assignment]
        bridge.refresh_status()
        self.assertEqual(self._wait_for_stops(1), 1)

        # Subsequent unsolicited PWR00 does not fire a second time
        bridge._apply_unsolicited("system-power", False)
        time.sleep(0.15)
        self.assertEqual(_FakeWebRadioHandler.received_requests.count(("POST", "/api/playback/stop")), 1)

    def test_non_net_or_invalid_transitions_do_not_stop(self) -> None:
        bridge = self._make_bridge()
        bridge._state.update({"online": True, "power": True, "source": "tv/cd"})
        bridge._apply_unsolicited("system-power", False)

        # False -> False on NET
        bridge._state.update({"online": True, "power": False, "source": "network"})
        bridge._apply_unsolicited("system-power", False)

        # None -> False on NET
        bridge._state.update({"online": False, "power": None, "source": "network"})
        bridge._apply_unsolicited("system-power", False)

        # True -> None (offline) on NET via refresh_status
        bridge._state.update({"online": True, "power": True, "source": "network"})

        class _OfflineCtrl:
            def get_status(self) -> dict:
                return {"online": False, "power": None, "source": None}

        bridge.controller = _OfflineCtrl()  # type: ignore[assignment]
        bridge.refresh_status()

        time.sleep(0.2)
        self.assertEqual(_FakeWebRadioHandler.received_requests.count(("POST", "/api/playback/stop")), 0)

    def test_disabled_flag_skips_stop(self) -> None:
        bridge = self._make_bridge(stop_on_power_off=False)
        bridge._state.update({"online": True, "power": True, "source": "network"})
        bridge._apply_unsolicited("system-power", False)
        time.sleep(0.2)
        self.assertEqual(_FakeWebRadioHandler.received_requests.count(("POST", "/api/playback/stop")), 0)


if __name__ == "__main__":
    unittest.main()
