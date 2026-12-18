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

    # Power Controls
    def power_on(self):
        return self._send_command("power on")

    def power_off(self):
        return self._send_command("power off")

    def power_status(self):
        return self._send_command("power query")

    # Volume Controls
    def set_volume(self, level: int):
        return self._send_command(f"volume {level}")

    def get_volume(self):
        return self._send_command("volume query")

    def set_source(self, source: Source):
        return self._send_command(f"source {source.value}")

    def set_listening_mode(self, mode: ListeningMode):
        return self._send_command(f"listening-mode {mode.value}")
 
    def get_source(self):
        return self._send_command("source query")

    def get_listening_mode(self):
        return self._send_command("listening-mode query")

    # Combined Status for UI
    def get_status(self):
        if not self.ip:
            return {
                "power": None,
                "volume": None,
                "source": None,
                "listening_mode": None,
                "online": False
            }
        # Query power status first. If this fails, the receiver is offline.
        p_status = self.power_status()
        if p_status is None:
            return {
                "power": None,
                "volume": None,
                "source": None,
                "listening_mode": None,
                "online": False
            }
        
        # Receiver is online, we can safely query the rest
        return {
            "power": p_status,
            "volume": self.get_volume(),
            "source": self.get_source(),
            "listening_mode": self.get_listening_mode(),
            "online": True
        }

    def get_message(self, timeout=1.0):
        with self.lock:
            if not self.receiver:
                return None
            try:
                msg = self.receiver.get(timeout=timeout)
                if msg:
                    try:
                        return eiscp.core.iscp_to_command(msg)
                    except ValueError:
                        return None
            except Exception as e:
                print(f"Error reading message: {e}")
                self.disconnect()
            return None

