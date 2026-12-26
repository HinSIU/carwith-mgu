"""Bluetooth + wpa_supplicant Wi-Fi Direct handoff helpers."""

import json
from pathlib import Path
import queue
import re
import socket
import subprocess
import sys
import threading

MAC_RE = re.compile(r"^(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$")
DIRECT_INTERFACE_RE = re.compile(r"^(?:wlan_bridge|p2p[-a-z0-9]{1,12})$")


class DirectError(RuntimeError):
    pass


def resolve_control_interface(configured):
    if configured and configured != "auto":
        return configured
    try:
        names = [name for _, name in socket.if_nameindex()]
    except OSError:
        names = []
    if "wlan0" in names:
        return "wlan0"
    for name in sorted(names):
        if re.fullmatch(r"wlan[0-9]+", name):
            return name
    return "wlan0"


class DirectHandoff:
    def __init__(self, payload_root, logger=None):
        self.payload_root = Path(payload_root)
        self.logger = logger or (lambda message: None)
        self.process = None
        self.peer = None
        self.phone = None
        self._stderr_thread = None

    def _log(self, message):
        try:
            self.logger(str(message))
        except Exception:
            pass

    def select_phone(self, phone=None, wake_adapter=False):
        args = [sys.executable, str(self.payload_root / "direct" / "p18_bluetooth.py"), "--select"]
        if phone:
            args.append(phone)
        if wake_adapter:
            args.append("--wake-adapter")
        try:
            result = subprocess.run(
                args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", timeout=15, check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise DirectError("BLUETOOTH_SELECT_FAILED: " + str(exc)) from None
        if result.stderr:
            for line in result.stderr.splitlines():
                if line.strip():
                    self._log(line.strip())
        if result.returncode != 0:
            raise DirectError("BLUETOOTH_SELECT_FAILED")
        try:
            data = json.loads(result.stdout.strip().splitlines()[-1])
        except (ValueError, IndexError):
            raise DirectError("BLUETOOTH_SELECT_INVALID_RESPONSE") from None
        phone_value = data.get("phone")
        if phone_value is not None and (not isinstance(phone_value, str) or not MAC_RE.fullmatch(phone_value)):
            raise DirectError("BLUETOOTH_SELECT_INVALID_PHONE")
        return phone_value, bool(data.get("adapterWoke"))

    def start(self, phone, control_interface, frequency, require_factory_bridge,
              name="", p2p_peer=None, timeout=85):
        if not MAC_RE.fullmatch(phone or ""):
            raise DirectError("INVALID_BLUETOOTH_PHONE")
        if not re.fullmatch(r"[a-zA-Z0-9_.-]{1,15}", control_interface or ""):
            raise DirectError("INVALID_CONTROL_INTERFACE")
        if require_factory_bridge and p2p_peer:
            raise DirectError("FACTORY_BRIDGE_CONFLICT")
        args = [
            sys.executable, str(self.payload_root / "direct" / "carlife_direct.py"),
            phone, control_interface, "", name or "", str(int(frequency)),
        ]
        if p2p_peer:
            args.extend(["--peer", p2p_peer])
        if require_factory_bridge:
            args.append("--require-factory-bridge")
        args.append("--hold-for-session")
        try:
            self.process = subprocess.Popen(
                args, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
            )
        except OSError as exc:
            raise DirectError("P2P_HELPER_START_FAILED: " + str(exc)) from None
        self.phone = phone
        process = self.process

        def drain_stderr():
            try:
                for line in process.stderr:
                    if line.strip():
                        self._log(line.strip())
            except Exception:
                pass

        self._stderr_thread = threading.Thread(target=drain_stderr, name="carwith-p2p-stderr", daemon=True)
        self._stderr_thread.start()
        first_line = queue.Queue(maxsize=1)

        def read_peer():
            try:
                first_line.put(process.stdout.readline())
            except Exception:
                first_line.put("")

        threading.Thread(target=read_peer, name="carwith-p2p-stdout", daemon=True).start()
        try:
            line = first_line.get(timeout=timeout)
        except queue.Empty:
            self.release()
            raise DirectError("P2P_NEGOTIATION_TIMEOUT") from None
        line = (line or "").strip()
        if not line:
            code = process.poll()
            self.release()
            raise DirectError("P2P_HELPER_FAILED: " + str(code))
        try:
            peer = json.loads(line)
        except ValueError:
            self.release()
            raise DirectError("P2P_HELPER_INVALID_RESPONSE") from None
        if not isinstance(peer, dict):
            self.release()
            raise DirectError("P2P_HELPER_INVALID_RESPONSE")
        address = peer.get("address")
        interface = peer.get("interface")
        if not isinstance(address, str) or not re.fullmatch(r"(?:[0-9]{1,3}\.){3}[0-9]{1,3}", address):
            self.release()
            raise DirectError("P2P_INVALID_PEER_ADDRESS")
        if not isinstance(interface, str) or not DIRECT_INTERFACE_RE.fullmatch(interface):
            self.release()
            raise DirectError("P2P_INVALID_INTERFACE")
        transport = peer.get("transport")
        if transport is not None and transport != "factory-p2p-bridge":
            self.release()
            raise DirectError("P2P_INVALID_TRANSPORT")
        self.peer = {"address": address, "interface": interface}
        if transport:
            self.peer["transport"] = transport
        return self.peer

    def poll(self):
        if self.process is None:
            return 0
        return self.process.poll()

    def release(self):
        process = self.process
        self.process = None
        self.peer = None
        if process is None:
            return
        try:
            if process.stdin is not None:
                process.stdin.close()
        except OSError:
            pass
        if process.poll() is None:
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                try:
                    process.terminate()
                    process.wait(timeout=2)
                except (OSError, subprocess.SubprocessError):
                    try:
                        process.kill()
                    except OSError:
                        pass
        for stream in (process.stdout, process.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        if self._stderr_thread is not None and self._stderr_thread is not threading.current_thread():
            self._stderr_thread.join(timeout=0.5)
        self._stderr_thread = None
