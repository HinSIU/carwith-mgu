"""Transparent CarLife TCP capture proxy for lab sessions.

The proxy listens on the CarLife channel ports (as the phone would) and
forwards every connection to the real phone host. Bytes are forwarded
unchanged; frame metadata and payloads are written to an NDJSON capture.
"""

import argparse
from pathlib import Path
import socket
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = ROOT / "packages" / "receiver-tool" / "payload"
if str(PAYLOAD) not in sys.path:
    sys.path.insert(0, str(PAYLOAD))

from capture import CaptureWriter  # noqa: E402
from common.carlife_protocol import CHANNELS, FrameDecoder, ProtocolError  # noqa: E402


class ProxyServer:
    def __init__(
        self,
        phone_host,
        listen_host="0.0.0.0",
        channels=None,
        listen_ports=None,
        target_ports=None,
        capture=None,
        connect_timeout=5.0,
        logger=None,
    ):
        self.phone_host = phone_host
        self.listen_host = listen_host
        self.channels = list(channels or CHANNELS)
        self.listen_ports = dict(listen_ports or {})
        self.target_ports = dict(target_ports or {})
        self.capture = capture
        self.connect_timeout = float(connect_timeout)
        self.logger = logger or (lambda message: None)
        self.listening_ports = {}
        self._stop = threading.Event()
        self._listeners = []
        self._threads = []
        self._connections = []
        self._lock = threading.Lock()

    def start(self):
        for channel in self.channels:
            index = channel["index"]
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.listen_host, int(self.listen_ports.get(index, channel["port"]))))
            listener.listen(4)
            self.listening_ports[index] = listener.getsockname()[1]
            self._listeners.append(listener)
            thread = threading.Thread(target=self._accept_loop, args=(channel, listener), daemon=True)
            self._threads.append(thread)
            thread.start()
            self.logger(
                "proxy channel {} ({}) listening on {}:{} -> {}:{}".format(
                    index,
                    channel["name"],
                    self.listen_host,
                    self.listening_ports[index],
                    self.phone_host,
                    self.target_ports.get(index, channel["port"]),
                )
            )
        return self

    def _accept_loop(self, channel, listener):
        while not self._stop.is_set():
            try:
                connection, address = listener.accept()
            except OSError:
                break
            with self._lock:
                self._connections.append(connection)
            thread = threading.Thread(
                target=self._serve_connection,
                args=(channel, connection, address),
                daemon=True,
            )
            thread.start()

    def _serve_connection(self, channel, receiver_side, address):
        index = channel["index"]
        target_port = int(self.target_ports.get(index, channel["port"]))
        try:
            phone_side = socket.create_connection((self.phone_host, target_port), timeout=self.connect_timeout)
        except OSError as exc:
            self.logger("channel {} connect {}:{} failed: {}".format(index, self.phone_host, target_port, exc))
            try:
                receiver_side.close()
            except OSError:
                pass
            return
        phone_side.settimeout(None)
        receiver_side.settimeout(None)
        with self._lock:
            self._connections.append(phone_side)
        done = threading.Event()
        self.logger("channel {} connected from {} -> {}".format(index, address, self.phone_host))

        def pump(source, destination, direction):
            decoder = FrameDecoder(index)
            try:
                while not self._stop.is_set() and not done.is_set():
                    try:
                        chunk = source.recv(65536)
                    except OSError:
                        break
                    if not chunk:
                        break
                    try:
                        frames = decoder.feed(chunk)
                        if self.capture is not None:
                            for frame in frames:
                                self.capture.record(direction, index, frame)
                    except ProtocolError as exc:
                        self.logger("channel {} parse error on {}: {}".format(index, direction, exc))
                    try:
                        destination.sendall(chunk)
                    except OSError:
                        break
            finally:
                done.set()

        first = threading.Thread(target=pump, args=(receiver_side, phone_side, "car->phone"), daemon=True)
        second = threading.Thread(target=pump, args=(phone_side, receiver_side, "phone->car"), daemon=True)
        first.start()
        second.start()
        done.wait()
        for sock in (receiver_side, phone_side):
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                sock.close()
            except OSError:
                pass
        first.join(timeout=1.0)
        second.join(timeout=1.0)

    def stop(self):
        self._stop.set()
        for listener in self._listeners:
            try:
                listener.close()
            except OSError:
                pass
        with self._lock:
            connections = list(self._connections)
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                connection.close()
            except OSError:
                pass
        self._listeners = []
        return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phone", required=True, help="phone IP/host running CarWith server")
    parser.add_argument("--bind", default="0.0.0.0", help="listen address for the receiver")
    parser.add_argument("--out", type=Path, help="NDJSON capture path")
    parser.add_argument("--payloads-dir", type=Path, help="directory for raw payload files")
    parser.add_argument("--redact", action="store_true")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    if args.out is None:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        args.out = Path("captures") / ("carwith-" + stamp + ".ndjson")
    logger = (lambda message: None) if args.quiet else (lambda message: print(message, flush=True))
    capture = CaptureWriter(args.out, payloads_dir=args.payloads_dir, redact=args.redact)
    server = ProxyServer(args.phone, listen_host=args.bind, capture=capture, logger=logger)
    try:
        server.start()
        logger("capture: " + str(args.out))
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger("stopping proxy")
    finally:
        server.stop()
        capture.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
