import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from diag.collect_diag import DEFAULT_COMMANDS, DiagCollector  # noqa: E402


class DiagCollectorTests(unittest.TestCase):
    def test_collects_files_and_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "target"
            config = root / "var/opt/carwith/config.json"
            config.parent.mkdir(parents=True)
            config.write_text('{"version":1,"mode":"direct"}\n', encoding="utf-8")
            status = root / "run/carwith/status.json"
            status.parent.mkdir(parents=True)
            status.write_text('{"state":"RUNNING"}\n', encoding="utf-8")
            discovery = root / "run/carwith/discovery/phones-wlan1.json"
            discovery.parent.mkdir(parents=True)
            discovery.write_text('{"version":2,"interface":"wlan1","devices":[]}\n', encoding="utf-8")
            uid_file = root / "var/opt/mgu-uplink/uids.d/carwith-receiver"
            uid_file.parent.mkdir(parents=True)
            uid_file.write_text("61010\n", encoding="utf-8")
            component = root / "var/opt/carwith-receiver/current/component.json"
            component.parent.mkdir(parents=True)
            component.write_text('{"id":"carwith-receiver","version":"9.9.9"}\n', encoding="utf-8")
            arp = root / "proc/net/arp"
            arp.parent.mkdir(parents=True)
            arp.write_text("header\n", encoding="utf-8")
            vehicle = root / "run/carwith/vehicle.json"
            vehicle.write_text('{"tpms":{"FL":{"pressureBar":2.4}}}\n', encoding="utf-8")
            protocol = root / "run/carwith/protocol.json"
            protocol.write_text('{"services":{"0x10030":{"count":1}}}\n', encoding="utf-8")
            mediasource = root / "run/carwith/mediasource.json"
            mediasource.write_text('{"version":1,"session":"s1","previousSessions":[]}\n', encoding="utf-8")
            media_config = root / "var/opt/carwith/media-config.json"
            media_config.write_text('{"uniqueRowFallback":false}\n', encoding="utf-8")
            knob = root / "run/carwith/knob.json"
            knob.write_text('{"seq":1,"events":[]}\n', encoding="utf-8")
            trace_log = root / "run/owner-carlife-wireless/trace.log"
            trace_log.parent.mkdir(parents=True)
            trace_log.write_text("wireless music stopped oemRoute=4->1 routeOwned=1 announced=1\n", encoding="utf-8")
            nav_icon = root / "run/carwith/nav-icon.png"
            nav_icon.write_bytes(b"\x89PNG\r\n\x1a\n")
            for name in ("hud", "lanes", "eta", "vision", "cluster-eta"):
                (root / ("run/carwith/" + name + ".json")).write_text('{"version":2}\n', encoding="utf-8")
            output = base / "out/carwith-diag-latest.tgz"

            collector = DiagCollector(
                root=root,
                runtime_dir=Path("/run/carwith"),
                config_dir=Path("/var/opt/carwith"),
                tool_dir=Path("/var/opt/carwith-receiver/current"),
                output=output,
                commands=(("fake", ["fake", "arg"]),),
                runner=lambda args: (0, "fake output"),
            )
            result = collector.collect()
            self.assertEqual(result, output)
            self.assertTrue(output.is_file())

            with tarfile.open(output) as archive:
                names = set(archive.getnames())
                self.assertIn("meta.json", names)
                self.assertIn("README.txt", names)
                self.assertIn("files/var/opt/carwith/config.json", names)
                self.assertIn("files/run/carwith/status.json", names)
                self.assertIn("files/run/carwith/discovery/phones-wlan1.json", names)
                self.assertIn("files/run/carwith/vehicle.json", names)
                self.assertIn("files/run/carwith/protocol.json", names)
                self.assertIn("files/run/carwith/mediasource.json", names)
                self.assertIn("files/var/opt/carwith/media-config.json", names)
                self.assertIn("files/run/carwith/knob.json", names)
                self.assertIn("files/run/owner-carlife-wireless/trace.log", names)
                self.assertIn("files/run/carwith/nav-icon.png", names)
                for name in ("hud", "lanes", "eta", "vision", "cluster-eta"):
                    self.assertIn("files/run/carwith/" + name + ".json", names)
                self.assertNotIn("files/run/carwith/weather.json", names)
                self.assertNotIn("files/var/opt/carwith/weather.json", names)
                self.assertIn("files/var/opt/mgu-uplink/uids.d/carwith-receiver", names)
                self.assertIn("files/proc/net/arp", names)
                self.assertIn("commands/fake.txt", names)
                meta = json.loads(archive.extractfile("meta.json").read().decode("utf-8"))
                self.assertEqual(meta["toolVersion"], "9.9.9")
                self.assertIn("files/var/opt/carwith/config.json", meta["files"])
                command_text = archive.extractfile("commands/fake.txt").read().decode("utf-8")
                self.assertIn("fake output", command_text)
                self.assertIn("[exit 0]", command_text)

    def test_journal_uses_session_start_and_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "target"
            transport = root / "run/carwith/transport.json"
            transport.parent.mkdir(parents=True)
            transport.write_text('{"startedAt": 1700000000000}\n', encoding="utf-8")
            calls = []

            def runner(args):
                calls.append(list(args))
                # First attempt (--since @epoch) is rejected; the collector must
                # retry with -n 3000.
                if "--since" in args:
                    return 1, "unknown option"
                return 0, "fallback log"

            collector = DiagCollector(
                root=root,
                runtime_dir=Path("/run/carwith"),
                config_dir=Path("/var/opt/carwith"),
                tool_dir=Path("/var/opt/carwith-receiver/current"),
                output=base / "out/diag.tgz",
                commands=(("journal-mediasource", ["journalctl", "-u", "carwith-mediasource", "__SINCE__"]),),
                runner=runner,
            )
            output = collector.collect()
            self.assertTrue(output.is_file())
            self.assertIn("--since", calls[0])
            self.assertIn("@1699999880", calls[0])
            fallback = calls[1]
            self.assertNotIn("--since", fallback)
            self.assertEqual(fallback[-2:], ["-n", "3000"])
            with tarfile.open(output) as archive:
                text = archive.extractfile("commands/journal-mediasource.txt").read().decode("utf-8")
                self.assertIn("fallback log", text)
                self.assertIn("-n 3000", text)

    def test_default_mediasource_commands_match_web_bundle(self):
        commands = {name: list(args) for name, args in DEFAULT_COMMANDS}
        journal = commands["journal-mediasource"]
        self.assertIn("-b", journal)
        self.assertEqual(journal[journal.index("-b") + 1], "0")
        self.assertIn("__SINCE__", journal)
        show = commands["systemctl-show-mediasource"]
        self.assertIn("show", show)
        self.assertIn("-p", show)
        self.assertEqual(
            show[show.index("-p") + 1],
            "ActiveState,SubState,NRestarts,ExecMainStartTimestamp,ExecMainStatus,Result,MainPID",
        )

    def test_journal_without_transport_uses_relative_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            calls = []

            def runner(args):
                calls.append(list(args))
                return 0, "log"

            collector = DiagCollector(
                root=base / "target",
                output=base / "out/diag.tgz",
                commands=(("journal-carwith", ["journalctl", "-u", "carwith-ui", "__SINCE__"]),),
                runner=runner,
            )
            collector.collect()
            self.assertIn("-800s", calls[0])


if __name__ == "__main__":
    unittest.main()
