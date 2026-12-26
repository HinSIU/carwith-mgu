import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tarfile
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from netd.config import DEFAULT_CONFIG  # noqa: E402


class ReceiverBuildTests(unittest.TestCase):
    def test_default_config_payload_matches_python_defaults(self):
        path = ROOT / "packages" / "receiver-tool" / "payload" / "config-default.json"
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), DEFAULT_CONFIG)

    def test_build_artifact_catalog_and_install_hooks(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node is required for install hook test")
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out = tmp / "dist"
            result = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "build-release.py"), "--out", str(out)],
                cwd=str(ROOT), capture_output=True, text=True, check=True,
            )
            summary = json.loads(result.stdout.strip().splitlines()[-1])
            artifact = out / "carwith-receiver@0.1.0.tgz"
            self.assertTrue(artifact.is_file())
            self.assertEqual(summary["artifact"], artifact.name)
            self.assertEqual(summary["sha256"], hashlib.sha256(artifact.read_bytes()).hexdigest())

            with tarfile.open(artifact) as archive:
                names = set(archive.getnames())
                self.assertIn("component.json", names)
                self.assertIn("units/carwith-netd.service", names)
                self.assertIn("files/install.js", names)
                self.assertIn("files/payload/netd/config.py", names)
                self.assertNotIn("files/component.json", names)
                component = json.loads(archive.extractfile("component.json").read().decode("utf-8"))
                for item in component["files"]:
                    data = archive.extractfile("files/" + item["path"]).read()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), item["sha256"])

            self.assertEqual(component["id"], "carwith-receiver")
            self.assertEqual(component["version"], "0.1.0")
            self.assertEqual(component["mguHmi"], ["ID7"])
            self.assertIs(component["internet"], True)
            self.assertEqual(component["uids"], [61010])
            self.assertEqual(component["activate"], ["node", "install.js", "activate"])
            self.assertEqual(component["deactivate"], ["node", "install.js", "deactivate"])
            self.assertEqual(component["check"], ["node", "install.js", "check"])
            self.assertEqual(component["restart"], ["carwith-netd.service"])
            self.assertEqual(component["recmgr"], ["carwith-netd"])
            self.assertIn("carwith-netd.service", [item["name"] for item in component["units"]])

            catalog = json.loads((out / "catalog.json").read_text(encoding="utf-8"))
            entry = catalog["components"][0]
            self.assertEqual(catalog["schema"], 2)
            self.assertEqual(entry["id"], "carwith-receiver")
            self.assertEqual(entry["artifact"]["sha256"], summary["sha256"])
            self.assertTrue(entry["artifact"]["url"].startswith(
                "https://github.com/HinSIU/carwith-mgu/releases/download/v0.1.0/"
            ))

            stage = out / "receiver-fixture"
            self.assertTrue((stage / "component.json").is_file())
            self.assertTrue((stage / "units" / "carwith-netd.service").is_file())
            self.assertTrue((stage / "files" / "payload-manifest.json").is_file())
            install_root = stage / "files"

            target = tmp / "target"
            python = target / "var/opt/mgu-python/current/bin/python3"
            python.parent.mkdir(parents=True)
            python.write_bytes(b"test")
            env = dict(os.environ)
            env["CARWITH_TEST_ROOT"] = str(target)

            def run(command):
                return subprocess.run(
                    [node, str(install_root / "install.js"), command],
                    cwd=str(install_root), env=env, capture_output=True, text=True,
                )

            check = run("check")
            self.assertEqual(check.returncode, 0, check.stderr)
            activate = run("activate")
            self.assertEqual(activate.returncode, 0, activate.stderr)
            self.assertEqual(
                json.loads(activate.stdout.strip().splitlines()[-1])["status"],
                "CarWith receiver activated; config preserved or initialized",
            )
            config_path = target / "var/opt/carwith/config.json"
            self.assertTrue(config_path.is_file())
            self.assertEqual(json.loads(config_path.read_text(encoding="utf-8")), DEFAULT_CONFIG)

            custom = '{"version":1,"mode":"direct","direct":{"enabled":false}}\n'
            config_path.write_text(custom, encoding="utf-8")
            again = run("activate")
            self.assertEqual(again.returncode, 0, again.stderr)
            self.assertEqual(config_path.read_text(encoding="utf-8"), custom)
            deactivate = run("deactivate")
            self.assertEqual(deactivate.returncode, 0, deactivate.stderr)
            self.assertTrue(config_path.is_file())

            bad = tmp / "bad"
            shutil.copytree(stage, bad)
            (bad / "files" / "payload" / "netd" / "config.py").write_bytes(b"tampered")
            failed = subprocess.run(
                [node, str(bad / "files" / "install.js"), "check"],
                cwd=str(bad / "files"), env=env, capture_output=True, text=True,
            )
            self.assertNotEqual(failed.returncode, 0)
            self.assertTrue(failed.stderr.strip().startswith("CW_PAYLOAD"))


if __name__ == "__main__":
    unittest.main()
