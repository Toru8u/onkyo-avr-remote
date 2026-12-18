import eiscp
import threading
from constants import Source, ListeningMode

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

