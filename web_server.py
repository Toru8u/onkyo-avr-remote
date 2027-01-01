import http.client
import json
import os
import queue
import signal
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse, urlsplit

from constants import (
    APP_VERSION,
    AUDYSSEY_MODES,
    DEFAULT_MAX_VOLUME,
    DIMMER_LEVELS,
    DYNAMIC_VOLUME_LEVELS,
    LATE_NIGHT_MODES,
    SLEEP_OPTIONS,
    SOURCE_ALIASES,
    SOURCE_LABELS,
    ListeningMode,
    Source,
)
from controller import OnkyoController, discover_receivers

WEB_DIR = Path(__file__).resolve().parent / "web"
INDEX_FILE = WEB_DIR / "index.html"
ICON_FILE = WEB_DIR / "icon.png"

POPULAR_MODES = [
    ListeningMode.STEREO,
    ListeningMode.DIRECT,
    ListeningMode.THX,
    ListeningMode.MOVIE,
    ListeningMode.MUSIC,
    ListeningMode.ALL_STEREO,
]


def _clamp_max_volume(value: object) -> int:
    try:
        return max(20, min(80, int(value)))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return DEFAULT_MAX_VOLUME


def _parse_bool_env(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off"}


def _is_net_source(source_value: object) -> bool:
    if not source_value:
        return False
    net_aliases = set(SOURCE_ALIASES[Source.NET])
    tokens = [part.strip().lower() for part in str(source_value).split(",") if part.strip()]
    return any(tok in net_aliases for tok in tokens)


class ReceiverBridge:
    """Thread-safe bridge between HTTP/SSE clients and OnkyoController."""

    def __init__(
        self,
        data_dir: Path,
        webradio_url: str = "",
        stop_webradio_on_power_off: bool = True,
    ):
        self.data_dir = data_dir
        self.config_path = self.data_dir / "config.json"
        self.webradio_url = _normalize_webradio_url(webradio_url)
        self.stop_webradio_on_power_off = bool(stop_webradio_on_power_off)
        self._state_lock = threading.RLock()
        self._sub_lock = threading.Lock()
        self._subscribers: set[queue.Queue[str]] = set()
        self._stop_event = threading.Event()
        self._auto_discover_attempted = False

        config = self._load_config()
        env_ip = os.environ.get("ONKYO_IP", "").strip()
        self.receiver_ip = (config.get("receiver_ip") or env_ip or "").strip()
        self.max_volume = _clamp_max_volume(config.get("max_volume", DEFAULT_MAX_VOLUME))

        self.controller = OnkyoController(self.receiver_ip)
        self._state = self._make_offline_state()
        self._thread = threading.Thread(target=self._run_loop, name="eiscp-bridge", daemon=True)

    def _make_offline_state(self) -> dict:
        return {
            "version": APP_VERSION,
            "receiver_ip": self.receiver_ip,
            "max_volume": self.max_volume,
            "online": False,
            "power": None,
            "volume": None,
            "muted": None,
            "source": None,
            "listening_mode": None,
            "audio_info": "",
            "video_info": "",
            "dimmer": None,
            "sleep": 0,
            "center_level": None,
            "subwoofer_level": None,
            "bass": None,
            "treble": None,
            "dynamic_volume": None,
            "dynamic_eq": None,
            "audyssey": None,
            "late_night": None,
            "music_optimizer": None,
            "cinema_filter": None,
        }

    def _load_config(self) -> dict:
        if self.config_path.exists():
            try:
                return json.loads(self.config_path.read_text(encoding="utf-8"))
            except Exception:
                pass
        return {}

    def _save_config(self) -> None:
        self.data_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "receiver_ip": self.receiver_ip,
            "max_volume": self.max_volume,
        }
        tmp_path = self.config_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp_path, self.config_path)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        self.controller.disconnect()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def get_snapshot(self) -> dict:
        with self._state_lock:
            return dict(self._state)

    def subscribe(self) -> queue.Queue[str]:
        q: queue.Queue[str] = queue.Queue(maxsize=32)
        with self._sub_lock:
            self._subscribers.add(q)
        return q

    def unsubscribe(self, q: queue.Queue[str]) -> None:
        with self._sub_lock:
            self._subscribers.discard(q)

    def _broadcast(self) -> None:
        payload = json.dumps(self.get_snapshot())
        with self._sub_lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                if q.full():
                    try:
                        q.get_nowait()
                    except queue.Empty:
                        pass
                q.put_nowait(payload)
            except queue.Full:
                pass

    def _notify_webradio_power_off(self) -> None:
        if not self.webradio_url or not self.stop_webradio_on_power_off:
            return
        base_url = self.webradio_url

        def _stop() -> None:
            conn: http.client.HTTPConnection | None = None
            try:
                conn, base_path = _open_upstream_connection(base_url, timeout=3.0)
                conn.request("POST", f"{base_path}/api/playback/stop")
                resp = conn.getresponse()
                resp.read()
                print(
                    f"Stopped WebRadio after Onkyo power off from NET (HTTP {resp.status})",
                    flush=True,
                )
            except Exception as exc:
                print(f"Failed to stop WebRadio on power off: {exc}", flush=True)
            finally:
                if conn is not None:
                    try:
                        conn.close()
                    except Exception:
                        pass

        threading.Thread(target=_stop, name="webradio-poweroff-stop", daemon=True).start()

    def refresh_status(self) -> dict:
        with self._state_lock:
            ip = self.receiver_ip
            max_vol = self.max_volume
            ctrl = self.controller

        if not ip:
            with self._state_lock:
                self._state = self._make_offline_state()
                snapshot = dict(self._state)
            self._broadcast()
            return snapshot

        status = ctrl.get_status()
        with self._state_lock:
            prev_power = self._state.get("power")
            prev_source = self._state.get("source")
            should_stop_radio = (
                prev_power is True
                and status.get("power") is False
                and _is_net_source(prev_source)
            )
            self._state = {
                **status,
                "version": APP_VERSION,
                "receiver_ip": ip,
                "max_volume": max_vol,
            }
            snapshot = dict(self._state)
        self._broadcast()
        if should_stop_radio:
            self._notify_webradio_power_off()
        return snapshot

    def update_config(self, receiver_ip: str | None = None, max_volume: object = None) -> dict:
        ip_changed = False
        with self._state_lock:
            if receiver_ip is not None:
                cleaned = receiver_ip.strip()
                if cleaned != self.receiver_ip:
                    self.receiver_ip = cleaned
                    ip_changed = True
            if max_volume is not None:
                self.max_volume = _clamp_max_volume(max_volume)
                self._state["max_volume"] = self.max_volume
            self._save_config()

            if ip_changed:
                self.controller.disconnect()
                self.controller = OnkyoController(self.receiver_ip)
                self._state = self._make_offline_state()

        if ip_changed:
            return self.refresh_status()
        self._broadcast()
        return self.get_snapshot()

    def handle_command(self, payload: dict) -> dict:
        with self._state_lock:
            ctrl = self.controller
            max_vol = self.max_volume
            cur = dict(self._state)

        if not self.receiver_ip:
            raise ValueError("No receiver IP configured.")

        action = str(payload.get("action") or "").strip()
        value = payload.get("value")

        def _require_sent(ok: bool) -> None:
            if not ok:
                raise RuntimeError("Failed to send command to receiver")

        if action == "power":
            if value == "toggle":
                target = not bool(cur.get("power"))
            else:
                target = bool(value)
            _require_sent(ctrl.power_on() if target else ctrl.power_off())
            time.sleep(0.8)
            snapshot = self.refresh_status()
            if target:
                t = threading.Timer(1.5, self.refresh_status)
                t.daemon = True
                t.start()
            return snapshot

        if action == "volume":
            vol = max(0, min(max_vol, int(value)))
            _require_sent(ctrl.set_volume(vol))
            with self._state_lock:
                self._state["volume"] = vol
        elif action == "volume_step":
            base = cur.get("volume")
            if base is None:
                base = ctrl.get_volume()
            if base is None:
                raise ValueError("Volume unavailable")
            vol = max(0, min(max_vol, int(base) + int(value)))
            _require_sent(ctrl.set_volume(vol))
            with self._state_lock:
                self._state["volume"] = vol
        elif action == "mute":
            if value == "toggle":
                target = not bool(cur.get("muted"))
            else:
                target = bool(value)
            _require_sent(ctrl.set_mute(target))
            with self._state_lock:
                self._state["muted"] = target
        elif action == "source":
            src = next((s for s in Source if s.value == str(value)), None)
            if src is None:
                raise ValueError(f"Unknown source: {value}")
            _require_sent(ctrl.set_source(src))
            with self._state_lock:
                self._state["source"] = src.value.lower()
        elif action == "listening_mode":
            mode = next((m for m in ListeningMode if m.value == str(value)), None)
            if mode is None:
                raise ValueError(f"Unknown listening mode: {value}")
            _require_sent(ctrl.set_listening_mode(mode))
            with self._state_lock:
                self._state["listening_mode"] = mode.value.lower()
        elif action == "dimmer":
            code = str(value)
            if code not in [c for c, _ in DIMMER_LEVELS]:
                raise ValueError(f"Invalid dimmer level: {code}")
            _require_sent(ctrl.set_dimmer(code))
            with self._state_lock:
                self._state["dimmer"] = code
        elif action == "sleep":
            minutes = int(value)
            _require_sent(ctrl.set_sleep(minutes))
            with self._state_lock:
                self._state["sleep"] = max(0, min(90, minutes))
        elif action == "scene":
            scene_name = str(value)
            if scene_name not in ("movie", "night", "music"):
                raise ValueError(f"Unknown scene: {scene_name}")
            ctrl.apply_scene(scene_name)
            time.sleep(0.35)
            return self.refresh_status()
        elif action == "radio_start":
            if not cur.get("power"):
                _require_sent(ctrl.power_on())
                time.sleep(0.8)
            _require_sent(ctrl.set_source(Source.NET))
            if isinstance(value, dict) and value.get("music_scene"):
                ctrl.apply_scene("music")
                time.sleep(0.35)
            return self.refresh_status()
        elif action == "center_step":
            _require_sent(ctrl.step_center_level(int(value)))
            if cur.get("center_level") is not None:
                with self._state_lock:
                    self._state["center_level"] = max(-12, min(12, int(cur["center_level"]) + int(value)))
        elif action == "center_set":
            db = max(-12, min(12, int(value)))
            _require_sent(ctrl.set_center_level(db))
            with self._state_lock:
                self._state["center_level"] = db
        elif action == "subwoofer_step":
            _require_sent(ctrl.step_subwoofer_level(int(value)))
            if cur.get("subwoofer_level") is not None:
                with self._state_lock:
                    self._state["subwoofer_level"] = max(-15, min(12, int(cur["subwoofer_level"]) + int(value)))
        elif action == "subwoofer_set":
            db = max(-15, min(12, int(value)))
            _require_sent(ctrl.set_subwoofer_level(db))
            with self._state_lock:
                self._state["subwoofer_level"] = db
        elif action == "bass_step":
            _require_sent(ctrl.step_bass(int(value)))
            if cur.get("bass") is not None:
                with self._state_lock:
                    self._state["bass"] = max(-10, min(10, int(cur["bass"]) + int(value)))
        elif action == "treble_step":
            _require_sent(ctrl.step_treble(int(value)))
            if cur.get("treble") is not None:
                with self._state_lock:
                    self._state["treble"] = max(-10, min(10, int(cur["treble"]) + int(value)))
        elif action == "dynamic_volume":
            code = str(value)
            _require_sent(ctrl.set_dynamic_volume(code))
            with self._state_lock:
                self._state["dynamic_volume"] = code
        elif action == "audyssey":
            code = str(value)
            _require_sent(ctrl.set_audyssey(code))
            with self._state_lock:
                self._state["audyssey"] = code
        elif action == "late_night":
            code = str(value)
            _require_sent(ctrl.set_late_night(code))
            with self._state_lock:
                self._state["late_night"] = code
        elif action == "dynamic_eq":
            enabled = bool(value)
            _require_sent(ctrl.set_dynamic_eq(enabled))
            with self._state_lock:
                self._state["dynamic_eq"] = enabled
        elif action == "music_optimizer":
            enabled = bool(value)
            _require_sent(ctrl.set_music_optimizer(enabled))
            with self._state_lock:
                self._state["music_optimizer"] = enabled
        elif action == "cinema_filter":
            enabled = bool(value)
            _require_sent(ctrl.set_cinema_filter(enabled))
            with self._state_lock:
                self._state["cinema_filter"] = enabled
        else:
            raise ValueError(f"Unsupported action: {action}")

        self._broadcast()
        return self.get_snapshot()

    def _apply_unsolicited(self, cmd_name: str, val: object) -> None:
        needs_full_refresh = False
        should_stop_radio = False
        with self._state_lock:
            self._state["online"] = True
            if cmd_name == "system-power":
                prev_power = self._state.get("power")
                prev_source = self._state.get("source")
                new_power = bool(val)
                self._state["power"] = new_power
                should_stop_radio = (
                    prev_power is True
                    and new_power is False
                    and _is_net_source(prev_source)
                )
                if new_power:
                    needs_full_refresh = True
                else:
                    self._state["audio_info"] = ""
            elif cmd_name == "master-volume" and isinstance(val, int):
                self._state["volume"] = val
            elif cmd_name == "audio-muting":
                self._state["muted"] = bool(val)
            elif cmd_name == "input-selector":
                self._state["source"] = str(val)
            elif cmd_name == "listening-mode":
                self._state["listening_mode"] = str(val)
            elif cmd_name == "audio-info":
                self._state["audio_info"] = str(val)
            elif cmd_name == "video-info":
                self._state["video_info"] = str(val)
            elif cmd_name == "dimmer":
                self._state["dimmer"] = str(val)
            elif cmd_name == "sleep" and isinstance(val, int):
                self._state["sleep"] = val
            elif cmd_name == "center-level":
                self._state["center_level"] = val
            elif cmd_name == "subwoofer-level":
                self._state["subwoofer_level"] = val
            elif cmd_name == "tone" and isinstance(val, tuple):
                self._state["bass"], self._state["treble"] = val
            elif cmd_name == "dynamic-volume":
                self._state["dynamic_volume"] = str(val)
            elif cmd_name == "audyssey":
                self._state["audyssey"] = str(val)
            elif cmd_name == "late-night":
                self._state["late_night"] = str(val)
            elif cmd_name == "dynamic-eq":
                self._state["dynamic_eq"] = bool(val)
            elif cmd_name == "music-optimizer":
                self._state["music_optimizer"] = bool(val)
            elif cmd_name == "cinema-filter":
                self._state["cinema_filter"] = bool(val)

        if needs_full_refresh:
            self.refresh_status()
        else:
            self._broadcast()
        if should_stop_radio:
            self._notify_webradio_power_off()

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            if not self.receiver_ip:
                if not self._auto_discover_attempted:
                    self._auto_discover_attempted = True
                    try:
                        found = discover_receivers(2.5)
                        if len(found) == 1:
                            self.update_config(receiver_ip=found[0]["host"])
                            continue
                    except Exception:
                        pass
                self._stop_event.wait(2.0)
                continue

            if not self.controller.is_online:
                self.refresh_status()
                if not self.controller.is_online:
                    self._stop_event.wait(5.0)
                continue

            msg = self.controller.get_message(timeout=0.15)
            if msg:
                cmd_name, val = msg
                self._apply_unsolicited(cmd_name, val)
            elif not self.controller.is_online:
                self.refresh_status()
            else:
                self._stop_event.wait(0.02)


def build_meta_payload(webradio_enabled: bool = False) -> dict:
    popular_set = set(POPULAR_MODES)
    return {
        "version": APP_VERSION,
        "webradio_enabled": webradio_enabled,
        "sources": [
            {
                "value": src.value,
                "label": SOURCE_LABELS[src],
                "aliases": list(SOURCE_ALIASES[src]),
            }
            for src in Source
        ],
        "popular_modes": [
            {
                "value": m.value,
                "label": m.name.replace("_", " "),
                "match_thx": m == ListeningMode.THX,
            }
            for m in POPULAR_MODES
        ],
        "extra_modes": [
            {
                "value": m.value,
                "label": m.value.replace("-", " ").capitalize(),
            }
            for m in ListeningMode
            if m not in popular_set
        ],
        "dimmer_levels": [{"code": c, "label": l} for c, l in DIMMER_LEVELS],
        "dynamic_volume_levels": [{"code": c, "label": l} for c, l in DYNAMIC_VOLUME_LEVELS],
        "audyssey_modes": [{"code": c, "label": l} for c, l in AUDYSSEY_MODES],
        "late_night_modes": [{"code": c, "label": l} for c, l in LATE_NIGHT_MODES],
        "sleep_options": list(SLEEP_OPTIONS),
    }


MAX_PROXY_BODY_BYTES = 16 * 1024 * 1024  # 16 MB for CSV uploads


def _normalize_webradio_url(raw: str | None) -> str:
    return (raw or "").strip().rstrip("/")


def _open_upstream_connection(base_url: str, timeout: float) -> tuple[http.client.HTTPConnection, str]:
    parsed = urlsplit(base_url)
    host = parsed.hostname
    if not host:
        raise ValueError(f"Invalid WEBRADIO_URL: {base_url}")
    port = parsed.port
    base_path = parsed.path.rstrip("/")
    if parsed.scheme == "https":
        conn: http.client.HTTPConnection = http.client.HTTPSConnection(host, port or 443, timeout=timeout)
    elif parsed.scheme == "http":
        conn = http.client.HTTPConnection(host, port or 80, timeout=timeout)
    else:
        raise ValueError(f"Unsupported WEBRADIO_URL scheme: {parsed.scheme}")
    return conn, base_path


class AVRThreadingServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(
        self,
        server_address,
        RequestHandlerClass,
        bridge: ReceiverBridge,
        webradio_url: str = "",
    ):
        self.bridge = bridge
        self.webradio_url = _normalize_webradio_url(webradio_url)
        self.meta_json = json.dumps(build_meta_payload(webradio_enabled=bool(self.webradio_url))).encode("utf-8")
        super().__init__(server_address, RequestHandlerClass)


class AVRRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args) -> None:
        return

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: object) -> None:
        body = json.dumps(payload).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or "0")
        if length < 0 or length > 65536:
            raise ValueError("Invalid request body size.")
        raw = self.rfile.read(length) if length else b"{}"
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Expected JSON object.")
        return data

    def _map_radio_path(self, route: str, query: str) -> str | None:
        if route in ("/radio", "/radio/"):
            target = "/"
        elif route == "/radio/health":
            target = "/health"
        elif route.startswith("/radio/api/"):
            target = route[len("/radio"):]
        else:
            return None
        return f"{target}?{query}" if query else target

    def _proxy_stream(self) -> None:
        webradio_url: str = self.server.webradio_url  # type: ignore[attr-defined]
        bridge: ReceiverBridge = self.server.bridge  # type: ignore[attr-defined]
        if not webradio_url:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "WebRadio integration not configured"})
            return

        conn: http.client.HTTPConnection | None = None
        try:
            conn, base_path = _open_upstream_connection(webradio_url, timeout=15.0)
            conn.request("GET", f"{base_path}/stream.mp3")
            resp = conn.getresponse()
            if resp.status != 200:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": f"WebRadio stream returned HTTP {resp.status}"})
                return

            self.close_connection = True
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", resp.getheader("Content-Type") or "audio/mpeg")
            self.send_header("Cache-Control", "no-cache, no-store")
            self.send_header("Pragma", "no-cache")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            while not bridge._stop_event.is_set():
                chunk = resp.read(4096)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError as exc:
            try:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": f"WebRadio stream unreachable: {exc}"})
            except OSError:
                pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def _proxy_radio_request(self, method: str, upstream_path: str) -> None:
        webradio_url: str = self.server.webradio_url  # type: ignore[attr-defined]
        if not webradio_url:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "WebRadio integration not configured"})
            return

        length_header = self.headers.get("Content-Length")
        body: bytes | None = None
        if method in ("POST", "PUT") and length_header is not None:
            try:
                length = int(length_header)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length header"})
                return
            if length < 0 or length > MAX_PROXY_BODY_BYTES:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Request body too large"})
                return
            body = self.rfile.read(length) if length > 0 else b""

        req_headers: dict[str, str] = {}
        content_type = self.headers.get("Content-Type")
        if content_type:
            req_headers["Content-Type"] = content_type
        accept = self.headers.get("Accept")
        if accept:
            req_headers["Accept"] = accept

        conn: http.client.HTTPConnection | None = None
        try:
            conn, base_path = _open_upstream_connection(webradio_url, timeout=30.0)
            conn.request(method, f"{base_path}{upstream_path}", body=body, headers=req_headers)
            resp = conn.getresponse()
            resp_body = resp.read()
            resp_ct = resp.getheader("Content-Type") or "application/octet-stream"
            resp_disp = resp.getheader("Content-Disposition")

            self.send_response(resp.status)
            self.send_header("Content-Type", resp_ct)
            if resp_disp:
                self.send_header("Content-Disposition", resp_disp)
            self.send_header("Content-Length", str(len(resp_body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if resp_body:
                self.wfile.write(resp_body)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except OSError as exc:
            try:
                self._send_json(HTTPStatus.BAD_GATEWAY, {"error": f"WebRadio service unreachable: {exc}"})
            except OSError:
                pass
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route == "/stream.mp3":
            self._proxy_stream()
            return

        upstream_path = self._map_radio_path(route, parsed.query)
        if upstream_path is not None:
            self._proxy_radio_request("GET", upstream_path)
            return

        if route in ("/", "/index.html"):
            if not INDEX_FILE.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "web/index.html not found"})
                return
            self._send_bytes(
                HTTPStatus.OK,
                "text/html; charset=utf-8",
                INDEX_FILE.read_bytes(),
            )
            return

        if route in ("/icon.png", "/favicon.ico"):
            if not ICON_FILE.exists():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "web/icon.png not found"})
                return
            body = ICON_FILE.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "image/png")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "public, max-age=86400")
            self.end_headers()
            self.wfile.write(body)
            return

        if route == "/api/health":
            self._send_json(HTTPStatus.OK, {"ok": True, "version": APP_VERSION})
            return

        if route == "/api/meta":
            self._send_bytes(HTTPStatus.OK, "application/json; charset=utf-8", self.server.meta_json)  # type: ignore[attr-defined]
            return

        if route == "/api/status":
            qs = parse_qs(parsed.query)
            bridge: ReceiverBridge = self.server.bridge  # type: ignore[attr-defined]
            snapshot = bridge.refresh_status() if qs.get("refresh") == ["1"] else bridge.get_snapshot()
            self._send_json(HTTPStatus.OK, snapshot)
            return

        if route == "/api/events":
            bridge = self.server.bridge  # type: ignore[attr-defined]
            self.close_connection = True
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache, no-transform")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            q = bridge.subscribe()
            try:
                initial = json.dumps(bridge.get_snapshot())
                self.wfile.write(f"data: {initial}\n\n".encode("utf-8"))
                self.wfile.flush()

                while not bridge._stop_event.is_set():
                    try:
                        payload = q.get(timeout=15.0)
                        self.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    except queue.Empty:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, OSError):
                pass
            finally:
                bridge.unsubscribe(q)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        route = parsed.path

        if route.startswith("/radio/api/"):
            upstream_path = self._map_radio_path(route, parsed.query)
            if upstream_path is not None:
                self._proxy_radio_request("POST", upstream_path)
                return

        bridge: ReceiverBridge = self.server.bridge  # type: ignore[attr-defined]

        try:
            body = self._read_json()
        except Exception as e:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
            return

        if route == "/api/discover":
            try:
                receivers = discover_receivers(2.5)
                self._send_json(HTTPStatus.OK, {"receivers": receivers})
            except Exception as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})
            return

        if route == "/api/config":
            try:
                snapshot = bridge.update_config(
                    receiver_ip=body.get("receiver_ip"),
                    max_volume=body.get("max_volume"),
                )
                self._send_json(HTTPStatus.OK, snapshot)
            except Exception as e:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
            return

        if route == "/api/command":
            try:
                snapshot = bridge.handle_command(body)
                self._send_json(HTTPStatus.OK, snapshot)
            except ValueError as e:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(e)})
            except Exception as e:
                self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(e)})
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_PUT(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/radio/api/"):
            upstream_path = self._map_radio_path(parsed.path, parsed.query)
            if upstream_path is not None:
                self._proxy_radio_request("PUT", upstream_path)
                return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    def do_DELETE(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path.startswith("/radio/api/"):
            upstream_path = self._map_radio_path(parsed.path, parsed.query)
            if upstream_path is not None:
                self._proxy_radio_request("DELETE", upstream_path)
                return
        self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})


def create_server(
    host: str | None = None,
    port: int | None = None,
    data_dir: Path | None = None,
    webradio_url: str | None = None,
    stop_webradio_on_power_off: bool | None = None,
) -> AVRThreadingServer:
    resolved_host = host if host is not None else os.environ.get("HOST", "0.0.0.0")
    resolved_port = port if port is not None else int(os.environ.get("PORT", "8080"))
    resolved_data = data_dir if data_dir is not None else Path(os.environ.get("DATA_DIR", "."))
    resolved_radio = _normalize_webradio_url(
        webradio_url if webradio_url is not None else os.environ.get("WEBRADIO_URL", "")
    )
    resolved_stop_on_off = (
        stop_webradio_on_power_off
        if stop_webradio_on_power_off is not None
        else _parse_bool_env("WEBRADIO_STOP_ON_POWER_OFF", True)
    )

    bridge = ReceiverBridge(
        resolved_data,
        webradio_url=resolved_radio,
        stop_webradio_on_power_off=resolved_stop_on_off,
    )
    bridge.start()
    print(f"Binding AVR Remote Web v{APP_VERSION} to http://{resolved_host}:{resolved_port}", flush=True)
    if resolved_radio:
        print(f"WebRadio proxy enabled -> {resolved_radio}", flush=True)
    try:
        return AVRThreadingServer((resolved_host, resolved_port), AVRRequestHandler, bridge, resolved_radio)
    except Exception:
        bridge.stop()
        raise


def main() -> None:
    server = create_server()
    host, port = server.server_address[:2]
    print(f"AVR Remote Web v{APP_VERSION} listening on http://{host}:{port}", flush=True)

    def _shutdown(_signum, _frame):
        threading.Thread(target=server.shutdown, daemon=True).start()

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    try:
        server.serve_forever()
    finally:
        server.bridge.stop()
        server.server_close()


if __name__ == "__main__":
    main()
