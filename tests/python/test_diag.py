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
                # retry with the capped fallback -n 600 (was 3000).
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
            self.assertEqual(fallback[-2:], ["-n", "600"])
            with tarfile.open(output) as archive:
                text = archive.extractfile("commands/journal-mediasource.txt").read().decode("utf-8")
                self.assertIn("fallback log", text)
                self.assertIn("-n 600", text)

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

    def test_default_new_service_commands_and_files(self):
        commands = {name: list(args) for name, args in DEFAULT_COMMANDS}
        status = commands["systemctl-status"]
        for unit in ("carwith-netd", "carwith-navd", "carwith-transport", "carwith-mediasource",
                     "carwith-cluster", "carwith-vehicle", "carwith-ui", "carwith-hud",
                     "carwith-vision", "carwith-cluster-eta"):
            self.assertIn(unit, status)
        show_props = ("ActiveState,SubState,UnitFileState,LoadState,NRestarts,"
                      "ExecMainStartTimestamp,ExecMainStatus,Result,MainPID,"
                      "ExecMainStartTimestampMonotonic,ActiveEnterTimestampMonotonic,Restart")
        for name, unit in (("systemctl-show-hud", "carwith-hud"),
                           ("systemctl-show-vision", "carwith-vision"),
                           ("systemctl-show-cluster-eta", "carwith-cluster-eta")):
            args = commands[name]
            self.assertIn("show", args)
            self.assertEqual(args[args.index("-p") + 1], show_props)
            self.assertEqual(args[-1], unit)
        for name, unit in (("journal-hud", "carwith-hud"), ("journal-vision", "carwith-vision"),
                           ("journal-cluster-eta", "carwith-cluster-eta"), ("journal-ui", "carwith-ui")):
            args = commands[name]
            self.assertEqual(args[args.index("-u") + 1], unit)
            self.assertEqual(args[args.index("-b") + 1], "0")
            self.assertIn("__SINCE__", args)
            self.assertEqual(args[args.index("-n") + 1], "400")
            self.assertIn("--no-pager", args)
        enabled = commands["systemctl-is-enabled"]
        for unit in ("carwith-hud", "carwith-vision", "carwith-cluster-eta"):
            self.assertIn(unit, enabled)
        self.assertIn("carwith-*", commands["systemctl-list-unit-files"])
        self.assertEqual(commands["ls-mgu-hud"][-1], "/dev/shm/mgu-hud")
        self.assertEqual(commands["ls-cluster-render"][-1], "/run/cluster-render")
        # old command names stay available for compatibility
        for old in ("journal-mediasource", "journal-mediasource-boot", "systemctl-mediasource",
                    "systemctl-show-mediasource", "journal-carwith", "systemctl-status-carlife"):
            self.assertIn(old, commands)

    def test_journal_limited_command_falls_back_to_600(self):
        commands = {name: list(args) for name, args in DEFAULT_COMMANDS}
        calls = []

        def runner(args):
            calls.append(list(args))
            if "--since" in args:
                return 1, "unknown option"
            return 0, "fallback log"

        with tempfile.TemporaryDirectory() as tmp:
            collector = DiagCollector(
                root=Path(tmp) / "target",
                output=Path(tmp) / "out/diag.tgz",
                commands=(("journal-hud", commands["journal-hud"]),),
                runner=runner,
            )
            output = collector.collect()
            self.assertTrue(output.is_file())
            fallback = calls[1]
            self.assertNotIn("--since", fallback)
            self.assertEqual(fallback[fallback.index("-n") + 1], "600")
            self.assertEqual(fallback.count("-n"), 1)

    def test_collects_vision_files_claims_status_and_eta_summary(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "target"
            cfg = root / "var/opt/carwith"
            cfg.mkdir(parents=True)
            (cfg / "vision-config.json").write_text('{"lane":{"borderInset":6}}\n', encoding="utf-8")
            (cfg / "hud-tuning.json").write_text('{"statusParse":"strict"}\n', encoding="utf-8")
            (cfg / "hud-maneuver-map.json").write_text('{"codes":{"5":"left"}}\n', encoding="utf-8")
            # calib crops and raw frames must never be bundled
            (cfg / "calib").mkdir()
            (cfg / "calib" / "lane-laneFullCard.png").write_bytes(b"\x89PNG\r\n\x1a\n")
            raw_frame = root / "run/carwith/vision/center.rgb"
            raw_frame.parent.mkdir(parents=True)
            raw_frame.write_bytes(b"\x00" * 2048)
            # cluster-render status.txt (large -> truncated to <= 64 KiB)
            status_txt = root / "run/cluster-render/status.txt"
            status_txt.parent.mkdir(parents=True)
            status_txt.write_text("slot 0x323 state 1 content 0x01000201 map 2\n" + "x" * 70000, encoding="utf-8")
            # /dev/shm/mgu-hud claims (<= 1 KiB each)
            shm = root / "dev/shm/mgu-hud"
            shm.mkdir(parents=True)
            (shm / "carwith_hud.json").write_text('{"held":true}\n', encoding="utf-8")
            (shm / "big.json").write_text('{"held":true,"pad":"' + "y" * 2000 + '"}', encoding="utf-8")
            (shm / "radio.standing").write_text('{"on":true}\n', encoding="utf-8")
            # eta templates summary (data must not be collected)
            import hashlib
            templates_raw = ('{"version":1,"width":16,"height":24,"chars":["0","1"],'
                             '"templates":{"0":"SECRET0","1":"SECRET1"},"hash":"abc"}').encode("utf-8")
            (cfg / "eta-templates.json").write_bytes(templates_raw)
            vision = root / "run/carwith/vision.json"
            vision.parent.mkdir(parents=True, exist_ok=True)
            vision.write_text(json.dumps({"eta": {"templatesLoaded": True,
                                                 "templatesSource": "/var/opt/carwith/eta-templates.json",
                                                 "templatesError": "", "lastDetail": "full lines=0"}}),
                              encoding="utf-8")
            output = base / "out/diag.tgz"
            collector = DiagCollector(root=root, output=output, commands=())
            collector.collect()
            with tarfile.open(output) as archive:
                names = set(archive.getnames())
                self.assertIn("files/var/opt/carwith/vision-config.json", names)
                self.assertIn("files/var/opt/carwith/hud-tuning.json", names)
                self.assertIn("files/var/opt/carwith/hud-maneuver-map.json", names)
                self.assertIn("files/run/cluster-render/status.txt", names)
                self.assertIn("files/dev/shm/mgu-hud/carwith_hud.json", names)
                self.assertNotIn("files/dev/shm/mgu-hud/big.json", names)
                self.assertFalse(any("calib" in name for name in names), "calibration crops not bundled")
                self.assertFalse(any("lane-laneFullCard.png" in name for name in names))
                self.assertFalse(any(name.endswith("center.rgb") for name in names))
                status_data = archive.extractfile("files/run/cluster-render/status.txt").read()
                self.assertTrue(status_data.startswith(b"slot 0x323"))
                self.assertIn(b"[truncated]", status_data)
                self.assertLessEqual(len(status_data), 64 * 1024 + 32)
                summary_name = "files/var/opt/carwith/eta-templates.summary.json"
                self.assertIn(summary_name, names)
                summary_raw = archive.extractfile(summary_name).read().decode("utf-8")
                self.assertNotIn("SECRET0", summary_raw)
                self.assertNotIn("SECRET1", summary_raw)
                summary = json.loads(summary_raw)
                self.assertTrue(summary["present"])
                self.assertEqual(summary["sha256"], hashlib.sha256(templates_raw).hexdigest())
                self.assertEqual(summary["charsCount"], 2)
                self.assertEqual(summary["templatesCount"], 2)
                self.assertEqual(summary["runtime"]["templatesLoaded"], True)
                self.assertEqual(len(summary["sha256"]), 64)
                self.assertEqual(summary["note"], "template data not collected")

    def test_new_reboot_evidence_commands_and_journal_caps(self):
        from diag import system_diag
        commands = {name: list(args) for name, args in DEFAULT_COMMANDS}
        for name in ("journal-previous-boot-errors", "journal-previous-boot-kernel",
                     "journal-previous-boot-critical", "journal-current-kernel-tail",
                     "journal-current-kernel-critical", "journal-storage", "pstore-list",
                     "watchdog-status", "thermal-zones", "power-supply", "last-boots"):
            self.assertIn(name, commands)
        errs = commands["journal-previous-boot-errors"]
        self.assertEqual(errs[errs.index("-b") + 1], "-1")
        self.assertEqual(errs[errs.index("-p") + 1], "err")
        self.assertEqual(errs[errs.index("-n") + 1], "80")
        kernel = commands["journal-previous-boot-kernel"]
        self.assertEqual(kernel[kernel.index("-b") + 1], "-1")
        self.assertIn("-k", kernel)
        self.assertEqual(kernel[kernel.index("-n") + 1], "200")
        critical = commands["journal-previous-boot-critical"]
        self.assertEqual(critical[critical.index("-b") + 1], "-1")
        self.assertIn("-g", critical)
        grep = critical[critical.index("-g") + 1]
        for word in ("panic", "Oops", "watchdog", "thermal", "oom", "Out of memory",
                     "killed process", "reboot", "Call Trace"):
            self.assertIn(word, grep)
        self.assertEqual(grep, system_diag.CRITICAL_GREP)
        tail = commands["journal-current-kernel-tail"]
        self.assertEqual(tail[tail.index("-b") + 1], "0")
        self.assertIn("-k", tail)
        self.assertEqual(tail[tail.index("-n") + 1], "100")
        self.assertIn("-g", commands["journal-current-kernel-critical"])
        self.assertEqual(commands["journal-storage"], ["journalctl", "--disk-usage"])
        self.assertIn("/sys/fs/pstore", commands["pstore-list"])
        self.assertTrue(any("/sys/class/watchdog" in arg for arg in commands["watchdog-status"]))
        self.assertTrue(any("thermal_zone" in arg for arg in commands["thermal-zones"]))
        self.assertTrue(any("power_supply" in arg for arg in commands["power-supply"]))
        self.assertEqual(commands["last-boots"], ["last", "-x", "-n", "20"])
        # journal-carwith / journal-mediasource are now explicitly capped at -n 400
        carwith = commands["journal-carwith"]
        self.assertEqual(carwith[carwith.index("-n") + 1], "400")
        self.assertIn("__SINCE__", carwith)
        mediasource = commands["journal-mediasource"]
        self.assertEqual(mediasource[mediasource.index("-n") + 1], "400")
        self.assertIn("__SINCE__", mediasource)
        # fallback for an explicit -n 400 command stays within 600 (not 3000)
        calls = []

        def runner(args):
            calls.append(list(args))
            if "--since" in args:
                return 1, "unknown option"
            return 0, "fallback log"

        with tempfile.TemporaryDirectory() as tmp:
            collector = DiagCollector(
                root=Path(tmp) / "target",
                output=Path(tmp) / "out/diag.tgz",
                commands=(("journal-carwith", carwith),),
                runner=runner,
            )
            collector.collect()
            fallback = calls[1]
            self.assertNotIn("--since", fallback)
            self.assertEqual(fallback[fallback.index("-n") + 1], "600")
            self.assertEqual(fallback.count("-n"), 1)

    def test_light_mode_skips_heavy_commands_and_large_files(self):
        from diag import boot_state
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "target"
            cfg = root / "var/opt/carwith"
            run = root / "run/carwith"
            cfg.mkdir(parents=True)
            run.mkdir(parents=True)
            (run / "status.json").write_text('{"state":"RUNNING"}\n', encoding="utf-8")
            (run / "media-cover.bin").write_bytes(b"\x89PNG\r\n")
            (run / "nav-icon.png").write_bytes(b"\x89PNG\r\n\x1a\nicon")
            (cfg / "config.json").write_text('{"version":1,"mode":"hotspot","psk":"secret"}\n', encoding="utf-8")
            (cfg / "vision-config.json").write_text('{"lane":{}}\n', encoding="utf-8")
            captures = cfg / "captures"
            captures.mkdir()
            (captures / "transport-1.bin").write_bytes(b"x" * 4096)
            # bootstate: two boots -> archive of boot-old under diagnostics/boots/
            state_dir = cfg / "diagnostics" / "bootstate"
            boot_state.record_heartbeat(state_dir, now_ms=1_700_000_000_000,
                                        boot_id_value="boot-old", kernel_tail_provider=lambda: "old kernel line\n",
                                        uptime=10.0)
            boot_state.record_heartbeat(state_dir, now_ms=1_700_000_100_000,
                                        boot_id_value="boot-new", kernel_tail_provider=lambda: "new kernel line\n",
                                        uptime=5.0)
            calls = []

            def runner(args):
                calls.append(list(args))
                return 0, "output of " + args[0]

            output = base / "out/light.tgz"
            collector = DiagCollector(root=root, output=output, runner=runner, light=True)
            collector.collect()
            self.assertFalse(any(args[:2] == ["systemctl", "status"] and "carwith-navd" in args
                                 for args in calls), "systemctl-status ran in light mode")
            self.assertFalse(any(args[0] == "busctl" for args in calls), "busctl ran in light mode")
            self.assertFalse(any(args[0] == "nft" for args in calls), "nft ran in light mode")
            self.assertFalse(any("p2p_probe" in " ".join(args) for args in calls), "p2p probe ran in light mode")
            self.assertFalse(any(args[0] == "journalctl" and "carwith-netd" in args for args in calls),
                             "journal-carwith ran in light mode")
            with tarfile.open(output) as archive:
                names = set(archive.getnames())
                self.assertIn("commands/journal-hud.txt", names)
                self.assertIn("commands/pstore-list.txt", names)
                self.assertIn("files/run/carwith/status.json", names)
                self.assertNotIn("files/run/carwith/media-cover.bin", names)
                self.assertNotIn("files/run/carwith/nav-icon.png", names)
                self.assertNotIn("files/var/opt/carwith/config.json", names)
                self.assertNotIn("files/var/opt/carwith/vision-config.json", names)
                self.assertFalse(any("captures/" in name for name in names), "captures bundled in light mode")
                self.assertIn("bootstate.json", names)
                self.assertIn("previous-boot-state.json", names)
                self.assertIn("previous-boot-kernel-tail.txt", names)
                doc = json.loads(archive.extractfile("bootstate.json").read().decode("utf-8"))
                self.assertTrue(doc["available"])
                self.assertTrue(doc["currentPresent"])
                self.assertEqual(doc["current"]["bootId"], "boot-new")
                self.assertEqual(doc["previousBootId"], "boot-old")
                self.assertEqual(doc["archives"][0]["bootId"], "boot-old")
                prev = json.loads(archive.extractfile("previous-boot-state.json").read().decode("utf-8"))
                self.assertTrue(prev["available"])
                self.assertEqual(prev["bootId"], "boot-old")
                self.assertEqual(prev["state"]["bootId"], "boot-old")
                self.assertEqual(prev["state"]["uptimeSeconds"], 10.0)
                self.assertIn("old kernel line",
                              archive.extractfile("previous-boot-kernel-tail.txt").read().decode("utf-8"))
                meta = json.loads(archive.extractfile("meta.json").read().decode("utf-8"))
                self.assertTrue(any("(light)" in item for item in meta["skipped"]))
            # full mode still includes captures + config and heavy commands
            calls.clear()
            full_output = base / "out/full.tgz"
            collector = DiagCollector(root=root, output=full_output, runner=runner)
            collector.collect()
            with tarfile.open(full_output) as archive:
                names = set(archive.getnames())
                self.assertIn("files/run/carwith/media-cover.bin", names)
                self.assertIn("files/var/opt/carwith/config.json", names)
                self.assertTrue(any("captures/" in name for name in names))

    def test_light_missing_commands_record_exit_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            output = base / "out/diag.tgz"
            collector = DiagCollector(
                root=base / "target",
                output=output,
                commands=(("pstore-list", ["ls", "-la", "/sys/fs/pstore"]),),
                runner=lambda args: (-1, "command not available: " + " ".join(args)),
            )
            collector.collect()
            with tarfile.open(output) as archive:
                text = archive.extractfile("commands/pstore-list.txt").read().decode("utf-8")
                self.assertIn("[exit -1]", text)
                self.assertIn("command not available", text)
                # bootstate absent -> structured summary files still written
                boot = json.loads(archive.extractfile("bootstate.json").read().decode("utf-8"))
                self.assertFalse(boot["available"])
                self.assertTrue(boot["error"])
                prev = json.loads(archive.extractfile("previous-boot-state.json").read().decode("utf-8"))
                self.assertFalse(prev["available"])
                self.assertTrue(prev["error"])

    def test_eta_templates_summary_cached_by_mtime_and_size(self):
        import hashlib as hashlib_mod
        import os as os_mod
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            root = base / "target"
            cfg = root / "var/opt/carwith"
            cfg.mkdir(parents=True)
            templates = cfg / "eta-templates.json"
            raw = ('{"version":1,"width":16,"height":24,"chars":["0"],'
                   '"templates":{"0":"SECRET0"}}').encode("utf-8")
            templates.write_bytes(raw)
            original = hashlib_mod.sha256
            calls = []

            def counting_sha256(data=b"", *args, **kwargs):
                calls.append(len(data) if hasattr(data, "__len__") else 0)
                return original(data, *args, **kwargs)

            with mock.patch("diag.collect_diag.hashlib.sha256", side_effect=counting_sha256):
                DiagCollector(root=root, output=base / "out/a.tgz", commands=()).collect()
                self.assertEqual(len(calls), 1, "first collect hashes eta-templates once")
                DiagCollector(root=root, output=base / "out/b.tgz", commands=()).collect()
                self.assertEqual(len(calls), 1, "unchanged (mtime_ns,size) reuses cached sha256")
                stat = templates.stat()
                # change content but keep byte size; bump mtime_ns explicitly
                changed = raw.replace(b"SECRET0", b"SECRET1")
                self.assertEqual(len(changed), len(raw))
                templates.write_bytes(changed)
                os_mod.utime(str(templates), ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))
                out = base / "out/c.tgz"
                DiagCollector(root=root, output=out, commands=()).collect()
                self.assertEqual(len(calls), 2, "changed file is re-hashed")
                with tarfile.open(out) as archive:
                    summary = json.loads(archive.extractfile(
                        "files/var/opt/carwith/eta-templates.summary.json").read().decode("utf-8"))
                    self.assertEqual(summary["sha256"], original(changed).hexdigest())
                    self.assertNotIn("SECRET1", json.dumps(summary))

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
