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
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from netd.config import DEFAULT_CONFIG, validate_config  # noqa: E402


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
            artifact = out / "carwith-receiver@0.11.5.tgz"
            app_artifact = out / "carwith_projection@0.11.5.tgz"
            self.assertTrue(artifact.is_file())
            self.assertTrue(app_artifact.is_file())
            self.assertEqual(summary["artifacts"], [app_artifact.name, artifact.name])
            self.assertEqual(summary["receiver"]["sha256"], hashlib.sha256(artifact.read_bytes()).hexdigest())
            self.assertEqual(summary["app"]["sha256"], hashlib.sha256(app_artifact.read_bytes()).hexdigest())

            with tarfile.open(artifact) as archive:
                names = set(archive.getnames())
                self.assertIn("component.json", names)
                self.assertIn("units/carwith-netd.service", names)
                self.assertIn("units/carwith-navd.service", names)
                self.assertIn("units/carwith-transport.service", names)
                self.assertIn("units/carwith-mediasource.service", names)
                self.assertIn("units/carwith-cluster.service", names)
                self.assertIn("units/carwith-vehicle.service", names)
                self.assertIn("units/carwith-ui.service", names)
                self.assertIn("units/carwith-hud.service", names)
                self.assertIn("units/carwith-vision.service", names)
                self.assertIn("units/carwith-cluster-eta.service", names)
                self.assertIn("files/install.js", names)
                self.assertIn("files/payload/netd/config.py", names)
                self.assertIn("files/payload/navd/navd.py", names)
                self.assertIn("files/payload/transport/transportd.py", names)
                self.assertIn("files/payload/transport/direct_handoff.py", names)
                self.assertIn("files/payload/direct/carlife_direct.py", names)
                self.assertIn("files/payload/direct/carlife_wpa_dbus.py", names)
                self.assertIn("files/payload/direct/p18_bluetooth.py", names)
                self.assertIn("files/payload/direct/p2p_probe.py", names)
                self.assertIn("files/payload/cluster/cluster_media.js", names)
                self.assertIn("files/payload/cluster/cluster_render_client.js", names)
                self.assertIn("files/payload/cluster/font-meta.json", names)
                self.assertIn("files/payload/cluster/font-atlas.bin.gz", names)
                self.assertIn("files/payload/cluster/units.js", names)
                self.assertIn("files/payload/cluster/car_schematic.js", names)
                self.assertNotIn("files/payload/cluster/weather_fetch.py", names)
                self.assertNotIn("files/payload/cluster/lyrics_fetch.py", names)
                self.assertIn("files/payload/cluster/vehicle_bridge.js", names)
                self.assertIn("files/payload/cluster/vehicle_manifest.json", names)
                self.assertIn("files/payload/cluster/someip_gen.js", names)
                for name in ("hud_util.js", "hud_icons_simple.js", "hud_layout.js", "hud_stage.js",
                             "hud_yield.js", "hud_render.js", "hud_nav.js", "cluster_eta.js"):
                    self.assertIn("files/payload/cluster/" + name, names)
                self.assertIn("files/payload/cluster/hud_maneuver_map.json", names)
                for name in ("carwith_vision.py", "frame_source.py", "vision_rois.py", "vision_layout.py",
                             "vision_lanes.py", "eta_ocr.py", "vision_calib.py", "vision_gate.py"):
                    self.assertIn("files/payload/vision/" + name, names)
                self.assertIn("files/payload/vision/lane_rois.json", names)
                self.assertIn("files/payload/vision/eta_rois.json", names)
                self.assertIn("files/payload/vision/eta_templates.json", names)
                self.assertIn("files/payload/ui/ui_service.py", names)
                self.assertIn("files/payload/display/factory-bridge.so", names)
                self.assertIn("files/payload/mediasource/mediasource.js", names)
                self.assertIn("files/payload/display/prepare.py", names)
                self.assertNotIn("files/component.json", names)
                component = json.loads(archive.extractfile("component.json").read().decode("utf-8"))
                for item in component["files"]:
                    data = archive.extractfile("files/" + item["path"]).read()
                    self.assertEqual(hashlib.sha256(data).hexdigest(), item["sha256"])

            self.assertEqual(component["id"], "carwith-receiver")
            self.assertEqual(component["version"], "0.11.5")
            self.assertEqual(component["requires"], {
                "mgu-python": "1.0.2", "mgu-deploy": "0.8.2", "cluster-render": "0.11.4",
            })
            self.assertEqual(component["mguHmi"], ["ID7"])
            self.assertIs(component["internet"], True)
            self.assertEqual(component["uids"], [61010])
            self.assertEqual(component["activate"], ["node", "install.js", "activate"])
            self.assertEqual(component["deactivate"], ["node", "install.js", "deactivate"])
            self.assertEqual(component["check"], ["install.js", "check"])
            self.assertEqual(component["restart"], [])
            self.assertEqual(component["recmgr"], [
                "carwith-netd", "carwith-navd", "carwith-transport", "carwith-mediasource",
                "carwith-cluster", "carwith-vehicle", "carwith-ui",
                "carwith-hud", "carwith-vision", "carwith-cluster-eta",
            ])
            self.assertEqual(
                sorted(item["name"] for item in component["units"]),
                ["carwith-cluster-eta.service", "carwith-cluster.service", "carwith-hud.service",
                 "carwith-mediasource.service", "carwith-navd.service",
                 "carwith-netd.service", "carwith-transport.service", "carwith-ui.service",
                 "carwith-vehicle.service", "carwith-vision.service"],
            )
            self.assertEqual(
                sorted(item["unit"] for item in component["enable"]),
                ["carwith-cluster-eta.service", "carwith-cluster.service", "carwith-hud.service",
                 "carwith-mediasource.service", "carwith-navd.service",
                 "carwith-netd.service", "carwith-transport.service", "carwith-ui.service",
                 "carwith-vehicle.service", "carwith-vision.service"],
            )
            self.assertTrue(all(item["target"] == "multi-user.target" for item in component["enable"]))

            with tarfile.open(app_artifact) as archive:
                app_names = set(archive.getnames())
                app_package = json.loads(archive.extractfile("package.json").read().decode("utf-8"))
                self.assertIn("javascript/app.js", app_names)
                self.assertIn("javascript/ui_model.js", app_names)
                self.assertIn("javascript/speller.js", app_names)
                self.assertIn("javascript/qr_png.js", app_names)
                self.assertIn("javascript/qrcodegen.js", app_names)
                self.assertIn("manifest.json", app_names)
                self.assertIn("permissions.json", app_names)
                self.assertIn("rhmiData/application.json", app_names)
                self.assertIn("rhmiData/uiDescriptions/ID7/application.xml", app_names)
                self.assertIn("rhmiData/uiDescriptions/ID7/uiDescription.json", app_names)
                self.assertIn("rhmiData/variantGroups/Common/images/carwith.png", app_names)
                self.assertEqual(app_package["name"], "carwith_projection")
                self.assertEqual(app_package["version"], "0.11.5")
                self.assertEqual(app_package["mguHmi"], ["ID7"])
                application = json.loads(archive.extractfile("rhmiData/application.json").read().decode("utf-8"))
                self.assertEqual(application["application"]["name"], "carwith_projection")
                self.assertEqual(application["application"]["uiDescriptions"][0]["hmi"], ["ID7"])

            catalog = json.loads((out / "catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(catalog["schema"], 2)
            entries = {item["id"]: item for item in catalog["components"]}
            self.assertEqual(sorted(entries), ["carwith-receiver", "carwith_projection"])
            entry = entries["carwith-receiver"]
            self.assertEqual(entry["artifact"]["sha256"], summary["receiver"]["sha256"])
            self.assertTrue(entry["artifact"]["url"].startswith(
                "https://github.com/HinSIU/carwith-mgu/releases/download/v0.11.5/"
            ))
            app_entry = entries["carwith_projection"]
            self.assertEqual(app_entry["requires"], {"carwith-receiver": "0.11.5"})
            self.assertEqual(app_entry["artifact"]["sha256"], summary["app"]["sha256"])
            self.assertEqual(app_entry["artifact"]["name"], app_artifact.name)

            usb_repo = out / "usb" / "mgu-repo" / "carwith-mgu"
            self.assertEqual(summary["usb"]["repo"], str(usb_repo))
            self.assertTrue((usb_repo / artifact.name).is_file())
            self.assertTrue((usb_repo / app_artifact.name).is_file())
            usb_catalog = json.loads((usb_repo / "catalog.json").read_text(encoding="utf-8"))
            self.assertEqual(usb_catalog["schema"], 2)
            usb_entries = {item["id"]: item for item in usb_catalog["components"]}
            self.assertEqual(usb_entries["carwith_projection"]["artifact"]["url"], app_artifact.name)
            self.assertEqual(usb_entries["carwith_projection"]["requires"], {"carwith-receiver": "0.11.5"})
            self.assertEqual(usb_entries["carwith-receiver"]["artifact"]["url"], artifact.name)
            self.assertEqual(
                json.loads((usb_repo / "mgu-copy.json").read_text(encoding="utf-8")),
                {"copyOf": "github:HinSIU/carwith-mgu"},
            )
            usb_zip = out / "carwith-mgu-usb-0.11.5.zip"
            self.assertTrue(usb_zip.is_file())
            self.assertEqual(summary["usb"]["zip"]["name"], usb_zip.name)
            self.assertEqual(summary["usb"]["zip"]["sha256"], hashlib.sha256(usb_zip.read_bytes()).hexdigest())
            with zipfile.ZipFile(usb_zip) as archive:
                zip_names = set(archive.namelist())
                self.assertIn("mgu-repo/carwith-mgu/catalog.json", zip_names)
                self.assertIn("mgu-repo/carwith-mgu/mgu-copy.json", zip_names)
                self.assertIn("mgu-repo/carwith-mgu/" + artifact.name, zip_names)
                self.assertIn("mgu-repo/carwith-mgu/" + app_artifact.name, zip_names)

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
                "CarWith receiver activated; restart the head unit to apply",
            )
            config_path = target / "var/opt/carwith/config.json"
            self.assertTrue(config_path.is_file())
            self.assertEqual(json.loads(config_path.read_text(encoding="utf-8")), DEFAULT_CONFIG)
            dropin = target / "etc/systemd/system/carlife.service.d/99-carwith-display.conf"
            self.assertTrue(dropin.is_file())
            dropin_text = dropin.read_text(encoding="utf-8")
            self.assertIn("factory-bridge.so", dropin_text)
            self.assertIn("prepare.py", dropin_text)
            state_path = target / "var/opt/carwith/display-state.json"
            self.assertTrue(state_path.is_file())

            custom = json.dumps({
                "version": 1, "mode": "auto", "customKeep": True,
                "direct": {"enabled": True, "phone": "AA:BB:CC:DD:EE:FF"},
                "display": {"media": False, "top": True, "bc": True},
            })
            config_path.write_text(custom, encoding="utf-8")
            again = run("activate")
            self.assertEqual(again.returncode, 0, again.stderr)
            migrated_text = config_path.read_text(encoding="utf-8")
            migrated = json.loads(migrated_text)
            self.assertEqual(migrated["mode"], "phone_hotspot")
            self.assertIs(migrated["direct"]["enabled"], False)
            self.assertEqual(migrated["direct"]["phone"], "AA:BB:CC:DD:EE:FF")
            self.assertIs(migrated["hotspot"]["requireDirect"], False)
            self.assertIs(migrated["customKeep"], True)
            self.assertEqual(migrated["display"], {"media": False, "top": True, "bc": True})
            # The migrated config keeps "display", so every Python service must accept it
            # (customKeep is a test-only field that migration preserves untouched).
            validate_config({k: v for k, v in migrated.items() if k != "customKeep"})
            # Migration is idempotent: a second activate leaves it untouched.
            self.assertEqual(run("activate").returncode, 0)
            self.assertEqual(config_path.read_text(encoding="utf-8"), migrated_text)
            deactivate = run("deactivate")
            self.assertEqual(deactivate.returncode, 0, deactivate.stderr)
            self.assertTrue(config_path.is_file())
            self.assertFalse(dropin.exists())
            self.assertFalse(state_path.exists())

            dropin.parent.mkdir(parents=True, exist_ok=True)
            dropin.write_text("[Service]\n# pre-existing\n", encoding="utf-8")
            self.assertEqual(run("activate").returncode, 0)
            self.assertIn("factory-bridge.so", dropin.read_text(encoding="utf-8"))
            self.assertEqual(run("deactivate").returncode, 0)
            self.assertEqual(dropin.read_text(encoding="utf-8"), "[Service]\n# pre-existing\n")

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
