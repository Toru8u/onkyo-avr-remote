import re
import select
import socket
import sys
import threading
import time
import types

try:
    import netifaces
except Exception:
    netifaces = None
    # eiscp.core imports netifaces unconditionally; provide a minimal stub on
    # platforms like Android where the native C extension may be unavailable.
    _netifaces_stub = types.ModuleType("netifaces")
    _netifaces_stub.AF_INET = getattr(socket, "AF_INET", 2)
    _netifaces_stub.interfaces = lambda: []
    _netifaces_stub.ifaddresses = lambda _iface: {}
    sys.modules["netifaces"] = _netifaces_stub

import eiscp
from constants import Source, ListeningMode


def parse_signed_hex(raw_val: str) -> int | None:
    """Parse Onkyo signed hex strings like '00', '+2', '-7', '+A', '-F'."""
    val = (raw_val or "").strip()
    if not val or val.upper() in ("N/A", "XX"):
        return None
    try:
        return int(val, 16)
    except ValueError:
        return None


def format_signed_hex(val: int) -> str:
    """Format an integer dB offset as Onkyo signed hex ('00', '+2', '-A')."""
    if val == 0:
        return "00"
    if val > 0:
        return f"+{val:X}"
    return f"-{abs(val):X}"


def parse_tone(raw_val: str) -> tuple[int | None, int | None]:
    """Parse TFR response like 'B+2T00' into (bass, treble)."""
    val = (raw_val or "").strip()
    m = re.match(r"^B([+-]?[0-9A-Fa-f]{1,2})T([+-]?[0-9A-Fa-f]{1,2})$", val)
    if not m:
        return None, None
    return parse_signed_hex(m.group(1)), parse_signed_hex(m.group(2))


def parse_signal_info(raw_val: str) -> str:
    """Format comma-separated IFA/IFV metadata into a readable summary."""
    parts = [
        p.strip()
        for p in (raw_val or "").split(",")
        if p.strip() and p.strip().upper() != "UNKNOWN"
    ]
    return " · ".join(parts)


def parse_sleep(raw_val: str) -> int:
    """Parse SLP hex minutes or OFF/N/A into integer minutes."""
    val = (raw_val or "").strip().upper()
    if not val or val in ("OFF", "00", "N/A"):
        return 0
    try:
        return int(val, 16)
    except ValueError:
        return 0


def _decode_iscp_value(msg: str, fallback: str) -> str:
    """Decode SLI/LMD raw payload to lowercase normalized string via eiscp."""
    try:
        _, decoded = eiscp.core.iscp_to_command(msg)
        if isinstance(decoded, (tuple, list)):
            return ",".join(str(x).lower() for x in decoded)
        return str(decoded).lower()
    except ValueError:
        return fallback.lower()


def parse_raw_message(msg: str) -> tuple[str, object] | None:
    """Parse a raw ISCP message like 'PWR01' or '!1MVL1C' into (event, value)."""
    if not msg:
        return None
    clean = msg.strip()
    if clean.startswith("!1"):
        clean = clean[2:]
    if len(clean) < 4:
        return None

    code = clean[:3].upper()
    val = clean[3:]
    val_upper = val.upper()

    if code == "PWR":
        return ("system-power", val_upper == "01")
    if code == "MVL":
        try:
            return ("master-volume", int(val, 16))
        except ValueError:
            return None
    if code == "AMT":
        return ("audio-muting", val_upper == "01")
    if code == "SLI":
        return ("input-selector", _decode_iscp_value(clean, val))
    if code == "LMD":
        return ("listening-mode", _decode_iscp_value(clean, val))
    if code == "DIM":
        return ("dimmer", val_upper)
    if code == "SLP":
        return ("sleep", parse_sleep(val))
    if code == "IFA":
        return ("audio-info", parse_signal_info(val))
    if code == "IFV":
        return ("video-info", parse_signal_info(val))
    if code == "CTL":
        return ("center-level", parse_signed_hex(val))
    if code == "SWL":
        return ("subwoofer-level", parse_signed_hex(val))
    if code == "TFR":
        return ("tone", parse_tone(val))
    if code == "ADV":
        return ("dynamic-volume", val_upper)
    if code == "ADQ":
        return ("dynamic-eq", val_upper == "01")
    if code == "ADY":
        return ("audyssey", val_upper)
    if code == "LTN":
        return ("late-night", val_upper)
    if code == "MOT":
        return ("music-optimizer", val_upper == "01")
    if code == "RAS":
        return ("cinema-filter", val_upper == "01")
    return None


def discover_receivers(timeout: float = 2.5) -> list[dict]:
    """Discover eISCP-compatible Onkyo/Pioneer receivers via UDP broadcast."""
    targets = ["255.255.255.255"]
    if netifaces is not None:
        try:
            for iface in netifaces.interfaces():
                ifaddrs = netifaces.ifaddresses(iface).get(netifaces.AF_INET, [])
                for addr_info in ifaddrs:
                    bcast = addr_info.get("broadcast")
                    if bcast and bcast not in targets:
                        targets.append(bcast)
        except Exception:
            pass

    probes = (
        eiscp.core.eISCPPacket("!xECNQSTN").get_raw(),
        eiscp.core.eISCPPacket("!pECNQSTN").get_raw(),
    )

    found: dict[str, dict] = {}
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.setblocking(False)
        sock.bind(("", 0))

        for target in targets:
            for probe in probes:
                try:
                    sock.sendto(probe, (target, eiscp.eISCP.ONKYO_PORT))
                except OSError:
                    pass

        deadline = time.monotonic() + max(0.2, timeout)
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            ready, _, _ = select.select([sock], [], [], remaining)
            if not ready:
                break
            try:
                data, addr = sock.recvfrom(1024)
            except OSError:
                break
            try:
                info = eiscp.core.parse_info(data)
            except Exception:
                continue

            identifier = info.get("identifier") or addr[0]
            found[identifier] = {
                "host": addr[0],
                "port": int(info.get("iscp_port") or eiscp.eISCP.ONKYO_PORT),
                "model": info.get("model_name") or "AV Receiver",
                "identifier": identifier,
            }
    finally:
        sock.close()

    return list(found.values())

class OnkyoController:
    def __init__(self, ip_address: str = ""):
        self.ip = (ip_address or "").strip()
        self.receiver = None
        self.is_online = False
        self.lock = threading.RLock()

    def connect(self):
        with self.lock:
            if not self.ip:
                return False
            if self.receiver is None:
                # Override connection timeout to prevent long UI freezes
                eiscp.eISCP.CONNECT_TIMEOUT = 2
                self.receiver = eiscp.eISCP(self.ip)
            return True

    def disconnect(self):
        with self.lock:
            if self.receiver:
                try:
                    self.receiver.disconnect()
                except Exception:
                    pass
                self.receiver = None
            self.is_online = False

    def _send_command(self, command: str):
        if not self.ip:
            return None
        with self.lock:
            try:
                if not self.connect():
                    return None
                result = self.receiver.command(command)
                self.is_online = True
                return result
            except Exception as e:
                print(f"Command failed: {command} -> {e}")
                self.disconnect()  # Clean up connection on failure
                return None

    def _send_raw(self, raw_command: str, disconnect_on_timeout: bool = False) -> str | None:
        if not self.ip:
            return None
        with self.lock:
            try:
                if not self.connect():
                    return None
                result = self.receiver.raw(raw_command)
                self.is_online = True
                return str(result).strip() if result is not None else None
            except OSError as e:
                print(f"Raw command failed: {raw_command} -> {e}")
                self.disconnect()
                return None
            except Exception as e:
                if disconnect_on_timeout:
                    print(f"Raw command failed: {raw_command} -> {e}")
                    self.disconnect()
                return None

    # Power Controls
    def power_on(self):
        return self._send_command("power on")

    def power_off(self):
        return self._send_command("power off")

    def power_status(self) -> bool | None:
        res = self._send_raw("PWRQSTN", disconnect_on_timeout=True)
        if res is None:
            return None
        parsed = parse_raw_message(res)
        return bool(parsed[1]) if parsed and parsed[0] == "system-power" else None

    # Volume & Mute Controls
    def set_volume(self, level: int):
        return self._send_command(f"volume {level}")

    def get_volume(self) -> int | None:
        res = self._send_raw("MVLQSTN")
        parsed = parse_raw_message(res or "")
        return parsed[1] if parsed and parsed[0] == "master-volume" else None

    def get_mute(self) -> bool | None:
        res = self._send_raw("AMTQSTN")
        parsed = parse_raw_message(res or "")
        return bool(parsed[1]) if parsed and parsed[0] == "audio-muting" else None

    def set_mute(self, enabled: bool):
        return self._send_raw("AMT01" if enabled else "AMT00")

    def toggle_mute(self):
        return self._send_raw("AMTTG")

    # Source & Listening Mode
    def set_source(self, source: Source):
        return self._send_command(f"source {source.value}")

    def set_listening_mode(self, mode: ListeningMode):
        if mode == ListeningMode.STEREO:
            return self._send_raw("LMD00")
        return self._send_command(f"listening-mode {mode.value}")

    def get_source(self) -> str | None:
        res = self._send_raw("SLIQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "input-selector" else None

    def get_listening_mode(self) -> str | None:
        res = self._send_raw("LMDQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "listening-mode" else None

    # Signal Info, Display & Sleep
    def get_audio_info(self) -> str:
        res = self._send_raw("IFAQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "audio-info" else ""

    def get_video_info(self) -> str:
        res = self._send_raw("IFVQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "video-info" else ""

    def get_dimmer(self) -> str | None:
        res = self._send_raw("DIMQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "dimmer" else None

    def set_dimmer(self, code: str):
        return self._send_raw(f"DIM{code}")

    def get_sleep(self) -> int:
        res = self._send_raw("SLPQSTN")
        parsed = parse_raw_message(res or "")
        return int(parsed[1]) if parsed and parsed[0] == "sleep" else 0

    def set_sleep(self, minutes: int):
        if minutes <= 0:
            return self._send_raw("SLPOFF")
        clamped = max(1, min(90, int(minutes)))
        return self._send_raw(f"SLP{clamped:02X}")

    # Channel Trims & Tone
    def get_center_level(self) -> int | None:
        res = self._send_raw("CTLQSTN")
        parsed = parse_raw_message(res or "")
        return parsed[1] if parsed and parsed[0] == "center-level" else None

    def set_center_level(self, db: int):
        clamped = max(-12, min(12, int(db)))
        return self._send_raw(f"CTL{format_signed_hex(clamped)}")

    def step_center_level(self, delta: int):
        return self._send_raw("CTLUP" if delta > 0 else "CTLDOWN")

    def get_subwoofer_level(self) -> int | None:
        res = self._send_raw("SWLQSTN")
        parsed = parse_raw_message(res or "")
        return parsed[1] if parsed and parsed[0] == "subwoofer-level" else None

    def set_subwoofer_level(self, db: int):
        clamped = max(-15, min(12, int(db)))
        return self._send_raw(f"SWL{format_signed_hex(clamped)}")

    def step_subwoofer_level(self, delta: int):
        return self._send_raw("SWLUP" if delta > 0 else "SWLDOWN")

    def get_tone(self) -> tuple[int | None, int | None]:
        res = self._send_raw("TFRQSTN")
        parsed = parse_raw_message(res or "")
        if parsed and parsed[0] == "tone":
            return parsed[1]
        return None, None

    def step_bass(self, delta: int):
        return self._send_raw("TFRBUP" if delta > 0 else "TFRBDOWN")

    def step_treble(self, delta: int):
        return self._send_raw("TFRTUP" if delta > 0 else "TFRTDOWN")

    # Audyssey & DSP Toggles
    def get_dynamic_volume(self) -> str | None:
        res = self._send_raw("ADVQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "dynamic-volume" else None

    def set_dynamic_volume(self, code: str):
        return self._send_raw(f"ADV{code}")

    def get_dynamic_eq(self) -> bool | None:
        res = self._send_raw("ADQQSTN")
        parsed = parse_raw_message(res or "")
        return bool(parsed[1]) if parsed and parsed[0] == "dynamic-eq" else None

    def set_dynamic_eq(self, enabled: bool):
        return self._send_raw("ADQ01" if enabled else "ADQ00")

    def get_audyssey(self) -> str | None:
        res = self._send_raw("ADYQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "audyssey" else None

    def set_audyssey(self, code: str):
        return self._send_raw(f"ADY{code}")

    def get_late_night(self) -> str | None:
        res = self._send_raw("LTNQSTN")
        parsed = parse_raw_message(res or "")
        return str(parsed[1]) if parsed and parsed[0] == "late-night" else None

    def set_late_night(self, code: str):
        return self._send_raw(f"LTN{code}")

    def get_music_optimizer(self) -> bool | None:
        res = self._send_raw("MOTQSTN")
        parsed = parse_raw_message(res or "")
        return bool(parsed[1]) if parsed and parsed[0] == "music-optimizer" else None

    def set_music_optimizer(self, enabled: bool):
        return self._send_raw("MOT01" if enabled else "MOT00")

    def get_cinema_filter(self) -> bool | None:
        res = self._send_raw("RASQSTN")
        parsed = parse_raw_message(res or "")
        return bool(parsed[1]) if parsed and parsed[0] == "cinema-filter" else None

    def set_cinema_filter(self, enabled: bool):
        return self._send_raw("RAS01" if enabled else "RAS00")

    # Quick Scenes
    def apply_scene(self, scene_name: str):
        if scene_name == "movie":
            self.set_listening_mode(ListeningMode.MOVIE)
            self.set_dimmer("02")
            self.set_dynamic_volume("00")
            self.set_late_night("00")
            self.set_cinema_filter(True)
            self.set_center_level(0)
            self.set_subwoofer_level(0)
        elif scene_name == "night":
            self.set_dynamic_volume("03")
            self.set_late_night("02")
            self.set_dimmer("02")
            self.set_center_level(2)
            self.set_subwoofer_level(-8)
        elif scene_name == "music":
            self.set_listening_mode(ListeningMode.STEREO)
            self.set_music_optimizer(True)
            self.set_dynamic_volume("00")
            self.set_dimmer("01")

    # Combined Status for UI
    def get_status(self) -> dict:
        offline = {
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
        if not self.ip:
            return offline

        p_status = self.power_status()
        if p_status is None:
            return offline

        if not p_status:
            return {
                **offline,
                "online": True,
                "power": False,
                "dimmer": self.get_dimmer(),
            }

        bass, treble = self.get_tone()
        return {
            "online": True,
            "power": True,
            "volume": self.get_volume(),
            "muted": self.get_mute(),
            "source": self.get_source(),
            "listening_mode": self.get_listening_mode(),
            "audio_info": self.get_audio_info(),
            "video_info": self.get_video_info(),
            "dimmer": self.get_dimmer(),
            "sleep": self.get_sleep(),
            "center_level": self.get_center_level(),
            "subwoofer_level": self.get_subwoofer_level(),
            "bass": bass,
            "treble": treble,
            "dynamic_volume": self.get_dynamic_volume(),
            "dynamic_eq": self.get_dynamic_eq(),
            "audyssey": self.get_audyssey(),
            "late_night": self.get_late_night(),
            "music_optimizer": self.get_music_optimizer(),
            "cinema_filter": self.get_cinema_filter(),
        }

    def get_message(self, timeout=1.0):
        with self.lock:
            if not self.receiver:
                return None
            try:
                msg = self.receiver.get(timeout=timeout)
                if msg:
                    return parse_raw_message(str(msg))
            except Exception as e:
                print(f"Error reading message: {e}")
                self.disconnect()
            return None

