import json
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from diag.collect_diag import DiagCollector  # noqa: E402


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
            nav_icon = root / "run/carwith/nav-icon.png"
            nav_icon.write_bytes(b"\x89PNG\r\n\x1a\n")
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
                self.assertIn("files/run/carwith/nav-icon.png", names)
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


if __name__ == "__main__":
    unittest.main()
