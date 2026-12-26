"""Replay captured CarLife frames as a simulated phone server."""

import argparse
from pathlib import Path
import socket
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[2]
PAYLOAD = ROOT / "packages" / "receiver-tool" / "payload"
if str(ROOT / "packages" / "lab-tools") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages" / "lab-tools"))
if str(PAYLOAD) not in sys.path:
    sys.path.insert(0, str(PAYLOAD))

from capture import load_capture  # noqa: E402
from common.carlife_protocol import CHANNELS, encode_frame  # noqa: E402


def records_for_channel(records, channel_index, direction="phone->car"):
    selected = []
    for record in records:
        channel = record.get("channel") or {}
        if channel.get("index") == channel_index and record.get("direction") == direction:
            selected.append(record)
    return selected


def play_records(sock, records, delay=0.0):
    for record in records:
        wire = encode_frame(
            int(record["channel"]["index"]),
            int(record["service"]),
            record.get("_payload", b""),
            int(record.get("timestamp") or 0),
        )
        sock.sendall(wire)
        if delay > 0:
            time.sleep(delay)
    return len(records)


class ReplayServer:
    def __init__(self, records, bind_host="127.0.0.1", channels=None, ports=None, delay=0.0, logger=None):
        self.records = records
        self.bind_host = bind_host
        self.channels = list(channels or CHANNELS)
        self.ports = dict(ports or {})
        self.delay = float(delay)
        self.logger = logger or (lambda message: None)
        self.listening_ports = {}
        self._listeners = []
        self._stop = threading.Event()

    def start(self):
        for channel in self.channels:
            index = channel["index"]
            listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((self.bind_host, int(self.ports.get(index, channel["port"]))))
            listener.listen(4)
            self.listening_ports[index] = listener.getsockname()[1]
            self._listeners.append(listener)
            thread = threading.Thread(target=self._accept_loop, args=(channel, listener), daemon=True)
            thread.start()
            self.logger("replay channel {} listening on {}:{}".format(index, self.bind_host, self.listening_ports[index]))
        return self

    def _accept_loop(self, channel, listener):
        index = channel["index"]
        while not self._stop.is_set():
            try:
                connection, _address = listener.accept()
            except OSError:
                break
            records = records_for_channel(self.records, index, "phone->car")
            try:
                connection.sendall(b"")
                play_records(connection, records, delay=self.delay)
                # Keep the channel open briefly so the receiver can consume the
                # replayed frames; closing happens on stop or when peer closes.
                self._wait_peer(connection)
            except OSError:
                pass
            finally:
                try:
                    connection.close()
                except OSError:
                    pass

    def _wait_peer(self, connection):
        connection.settimeout(0.5)
        while not self._stop.is_set():
            try:
                data = connection.recv(4096)
            except socket.timeout:
                continue
            except OSError:
                return
            if not data:
                return

    def stop(self):
        self._stop.set()
        for listener in self._listeners:
            try:
                listener.close()
            except OSError:
                pass
        self._listeners = []
        return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--capture", type=Path, required=True)
    parser.add_argument("--bind", default="127.0.0.1")
    parser.add_argument("--delay", type=float, default=0.0)
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args(argv)
    records = load_capture(args.capture)
    logger = (lambda message: None) if args.quiet else (lambda message: print(message, flush=True))
    server = ReplayServer(records, bind_host=args.bind, delay=args.delay, logger=logger)
    try:
        server.start()
        logger("replay server ready; press Ctrl+C to stop")
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger("stopping replay")
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
