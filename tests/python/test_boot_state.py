import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "receiver-tool" / "payload"))

from diag import boot_state  # noqa: E402


def _bump_mtime(path, seconds):
    os.utime(str(path), (seconds, seconds))


class BootStateTests(unittest.TestCase):
    def test_snapshot_derives_boot_time_from_uptime(self):
        snap = boot_state.snapshot(
            now_ms=1_700_000_600_000,
            boot_id_value="boot-new",
            uptime=100.0,
            loadavg={"one": 1.5, "five": 1.0, "fifteen": 0.5},
            mem={"memFreeKb": 100, "memAvailableKb": 200, "swapFreeKb": 300, "swapTotalKb": 400},
            oom_kill=2,
            thermal_max=None,
        )
        self.assertEqual(snap["version"], 1)
        self.assertEqual(snap["bootId"], "boot-new")
        self.assertEqual(snap["capturedAt"], 1_700_000_600_000)
        self.assertEqual(snap["uptimeSeconds"], 100.0)
        self.assertEqual(snap["bootTimeEpoch"], 1_700_000_500.0)
        self.assertEqual(snap["loadavg"]["one"], 1.5)
        self.assertEqual(snap["mem"]["swapTotalKb"], 400)
        self.assertEqual(snap["oomKill"], 2)
        self.assertIsNone(snap["thermalMaxC"])
        # unknown uptime -> bootTimeEpoch null (never guessed from RTC)
        snap2 = boot_state.snapshot(now_ms=1000, boot_id_value="b", uptime=None)
        self.assertIsNone(snap2["bootTimeEpoch"])
        self.assertIsNone(snap2["uptimeSeconds"])

    def test_temp_to_celsius_and_truncate_tail(self):
        self.assertEqual(boot_state.temp_to_celsius("45000"), 45.0)
        self.assertEqual(boot_state.temp_to_celsius(42000), 42.0)
        self.assertEqual(boot_state.temp_to_celsius("45"), 45.0)
        self.assertIsNone(boot_state.temp_to_celsius(""))
        self.assertIsNone(boot_state.temp_to_celsius("bad"))
        text = "line1\n" + ("x" * 5000) + "\nlast\n"
        cut = boot_state.truncate_tail_text(text, 100)
        self.assertLessEqual(len(cut.encode("utf-8")), 100)
        self.assertTrue(cut.endswith("last\n"))
        self.assertNotIn("line1", cut)

    def test_boot_change_archives_previous_boot(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "diagnostics" / "bootstate"
            r1 = boot_state.record_heartbeat(
                state_dir, now_ms=1_700_000_000_000, boot_id_value="boot-old",
                kernel_tail_provider=lambda: "old kernel line\n", uptime=1000.0,
            )
            self.assertFalse(r1["bootChanged"])
            self.assertEqual(r1["error"], "")
            current = json.loads((state_dir / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(current["bootId"], "boot-old")
            self.assertEqual(current["bootTimeEpoch"], 1_699_999_000.0)
            self.assertEqual((state_dir / "kernel-tail.txt").read_text(encoding="utf-8"),
                             "old kernel line\n")
            boots_dir = Path(tmp) / "diagnostics" / "boots"
            self.assertFalse(boots_dir.exists())

            # same boot again: no archive, just a refreshed current.json
            r2 = boot_state.record_heartbeat(
                state_dir, now_ms=1_700_000_050_000, boot_id_value="boot-old",
                kernel_tail_provider=lambda: "old kernel line\n", uptime=1050.0,
            )
            self.assertFalse(r2["bootChanged"])
            self.assertFalse(boots_dir.exists())

            # new boot id -> previous boot archived
            r3 = boot_state.record_heartbeat(
                state_dir, now_ms=1_700_000_600_000, boot_id_value="boot-new",
                kernel_tail_provider=lambda: "new kernel line\n", uptime=100.0,
            )
            self.assertTrue(r3["bootChanged"])
            self.assertEqual(r3["previousBootId"], "boot-old")
            self.assertEqual(r3["previousBootLastState"]["bootId"], "boot-old")
            self.assertEqual(r3["previousBootLastState"]["capturedAt"], 1_700_000_050_000)
            self.assertEqual(r3["previousBootKernelTail"], "old kernel line\n")
            archive = boots_dir / "boot-old"
            self.assertEqual(r3["archivedTo"], str(archive))
            archived_state = json.loads((archive / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(archived_state["bootId"], "boot-old")
            self.assertEqual((archive / "kernel-tail.txt").read_text(encoding="utf-8"),
                             "old kernel line\n")
            current = json.loads((state_dir / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(current["bootId"], "boot-new")
            self.assertEqual((state_dir / "kernel-tail.txt").read_text(encoding="utf-8"),
                             "new kernel line\n")
            # no temporary atomic-write leftovers
            leftovers = [p.name for p in state_dir.iterdir() if ".tmp-" in p.name]
            self.assertEqual(leftovers, [])

            # previous boot load + gapSeconds via uptime-derived bootTimeEpoch
            prev = boot_state.load_previous_boot(state_dir, current_boot_id="boot-new")
            self.assertTrue(prev["available"])
            self.assertEqual(prev["bootId"], "boot-old")
            self.assertEqual(prev["state"]["bootId"], "boot-old")
            self.assertEqual(prev["kernelTail"], "old kernel line\n")
            self.assertEqual(prev["error"], "")
            # new bootTimeEpoch = 1_700_000_600 - 100 = 1_700_000_500
            # previous capturedAt = 1_700_000_050 s -> gap 450 s
            self.assertEqual(prev["gapSeconds"], 450.0)

    def test_rotation_keeps_newest_three_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "diagnostics" / "bootstate"
            boots_dir = Path(tmp) / "diagnostics" / "boots"
            for index in range(1, 6):
                result = boot_state.record_heartbeat(
                    state_dir, now_ms=1_700_000_000_000 + index * 100_000,
                    boot_id_value="boot-%d" % index,
                    kernel_tail_provider=lambda i=index: "tail %d\n" % i,
                    uptime=10.0 + index,
                )
                if index > 1:
                    self.assertTrue(result["bootChanged"])
                    # creation order is also the tie-break order (boot-i names)
            names = sorted(p.name for p in boots_dir.iterdir() if p.is_dir())
            self.assertEqual(len(names), 3)
            self.assertEqual(names, ["boot-2", "boot-3", "boot-4"])
            # newest archive is the last previous boot
            prev = boot_state.load_previous_boot(state_dir, current_boot_id="boot-5",
                                                 uptime=15.0, now_sec=1_700_000_500.0)
            self.assertEqual(prev["bootId"], "boot-4")
            index = boot_state.boots_index(state_dir)
            self.assertEqual([item["bootId"] for item in index], ["boot-4", "boot-3", "boot-2"])
            self.assertEqual(index[0]["statePresent"], True)
            self.assertGreater(index[0]["kernelTailBytes"], 0)

    def test_rotation_size_cap_deletes_oldest(self):
        with tempfile.TemporaryDirectory() as tmp:
            boots = Path(tmp) / "boots"
            for name, mtime in (("b1", 100), ("b2", 200), ("b3", 300)):
                directory = boots / name
                directory.mkdir(parents=True)
                (directory / "state.json").write_text('{"bootId":"%s"}\n' % name, encoding="utf-8")
                (directory / "kernel-tail.txt").write_bytes(b"x" * (600 * 1024))
                _bump_mtime(directory, mtime)
            boot_state._rotate_boots(boots, keep=3, max_total=1024 * 1024)
            remaining = sorted(p.name for p in boots.iterdir())
            # 3 * 600 KiB exceeds 1 MiB: oldest removed until the total fits
            self.assertEqual(remaining, ["b3"])

    def test_tail_written_only_when_changed_or_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "bootstate"
            writes = []
            original = boot_state._atomic_write_bytes

            def spy(path, data, mode=0o640):
                writes.append((Path(path).name, data))
                return original(path, data, mode)

            boot_state._atomic_write_bytes = spy
            try:
                boot_state.record_heartbeat(state_dir, now_ms=1000, boot_id_value="b1",
                                            kernel_tail_provider=lambda: None, uptime=1.0)
                self.assertFalse((state_dir / "kernel-tail.txt").exists())
                boot_state.record_heartbeat(state_dir, now_ms=2000, boot_id_value="b1",
                                            kernel_tail_provider=lambda: "tail A\n", uptime=2.0)
                self.assertEqual([n for n, _ in writes].count("kernel-tail.txt"), 1)
                self.assertEqual((state_dir / "kernel-tail.txt").read_text(encoding="utf-8"), "tail A\n")
                # unchanged tail -> not rewritten (current.json still updated)
                boot_state.record_heartbeat(state_dir, now_ms=3000, boot_id_value="b1",
                                            kernel_tail_provider=lambda: "tail A\n", uptime=3.0)
                self.assertEqual([n for n, _ in writes].count("kernel-tail.txt"), 1)
                # changed tail -> rewritten
                boot_state.record_heartbeat(state_dir, now_ms=4000, boot_id_value="b1",
                                            kernel_tail_provider=lambda: "tail B\n", uptime=4.0)
                self.assertEqual([n for n, _ in writes].count("kernel-tail.txt"), 2)
                self.assertEqual((state_dir / "kernel-tail.txt").read_text(encoding="utf-8"), "tail B\n")
                # provider raising is swallowed (existing tail kept, no crash)
                def boom():
                    raise RuntimeError("boom")
                result = boot_state.record_heartbeat(state_dir, now_ms=5000, boot_id_value="b1",
                                                     kernel_tail_provider=boom, uptime=5.0)
                self.assertEqual(result["error"], "")
                self.assertEqual((state_dir / "kernel-tail.txt").read_text(encoding="utf-8"), "tail B\n")
            finally:
                boot_state._atomic_write_bytes = original

    def test_new_boot_without_kernel_tail_clears_old_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "bootstate"
            boot_state.record_heartbeat(state_dir, now_ms=1000, boot_id_value="b1",
                                        kernel_tail_provider=lambda: "old boot\n", uptime=10.0)
            result = boot_state.record_heartbeat(state_dir, now_ms=2000, boot_id_value="b2",
                                                 kernel_tail_provider=lambda: "", uptime=2.0)
            self.assertTrue(result["bootChanged"])
            self.assertEqual((state_dir / "kernel-tail.txt").read_text(encoding="utf-8"), "")
            archive = Path(tmp) / "boots" / "b1"
            self.assertEqual((archive / "kernel-tail.txt").read_text(encoding="utf-8"), "old boot\n")

    def test_empty_boot_id_never_archives(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "bootstate"
            boot_state.record_heartbeat(state_dir, now_ms=1000, boot_id_value="b1",
                                        kernel_tail_provider=lambda: "x\n", uptime=1.0)
            result = boot_state.record_heartbeat(state_dir, now_ms=2000, boot_id_value="",
                                                 kernel_tail_provider=lambda: "y\n", uptime=2.0)
            self.assertFalse(result["bootChanged"])
            self.assertFalse((Path(tmp) / "boots").exists())
            current = json.loads((state_dir / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(current["bootId"], "")

    def test_duplicate_archive_is_not_rewritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "bootstate"
            boots_dir = Path(tmp) / "boots"
            boot_state.record_heartbeat(state_dir, now_ms=1000, boot_id_value="b1",
                                        kernel_tail_provider=lambda: "old\n", uptime=1.0)
            # Simulate a crash after archiving but before current.json was updated:
            # manually copy the old state/tail into the archive location.
            target = boots_dir / "b1"
            target.mkdir(parents=True)
            existing = {"version": 1, "bootId": "b1", "capturedAt": 1, "marker": "already-archived"}
            (target / "state.json").write_text(json.dumps(existing), encoding="utf-8")
            (target / "kernel-tail.txt").write_text("already archived tail\n", encoding="utf-8")
            result = boot_state.record_heartbeat(state_dir, now_ms=2000, boot_id_value="b2",
                                                 kernel_tail_provider=lambda: "new\n", uptime=2.0)
            self.assertTrue(result["bootChanged"])
            self.assertEqual(result["previousBootLastState"]["marker"], "already-archived")
            self.assertEqual(result["previousBootKernelTail"], "already archived tail\n")
            saved = json.loads((target / "state.json").read_text(encoding="utf-8"))
            self.assertEqual(saved["marker"], "already-archived")
            self.assertEqual(len([p for p in boots_dir.iterdir() if p.is_dir()]), 1)
            current = json.loads((state_dir / "current.json").read_text(encoding="utf-8"))
            self.assertEqual(current["bootId"], "b2")

    def test_gap_seconds_rtc_jump_and_missing_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "bootstate"
            boots_dir = Path(tmp) / "boots"
            archive = boots_dir / "old"
            archive.mkdir(parents=True)
            # previous capture far in the "future" because the RTC jumped back
            state = {"version": 1, "bootId": "old", "capturedAt": 1_800_000_000_000, "uptimeSeconds": 5}
            (archive / "state.json").write_text(json.dumps(state), encoding="utf-8")
            _bump_mtime(archive, 500)
            # no current.json yet: compute new bootTimeEpoch from injected uptime/now
            prev = boot_state.load_previous_boot(
                state_dir, boots_dir=boots_dir, current_boot_id="new",
                uptime=100.0, now_sec=1_700_000_600.0,
            )
            self.assertEqual(prev["gapSeconds"], 0.0)
            # uptime unavailable -> gapSeconds null (never subtract RTC directly)
            prev2 = boot_state.load_previous_boot(
                state_dir, boots_dir=boots_dir, current_boot_id="new", uptime=None, now_sec=None,
            )
            self.assertIsNone(prev2["gapSeconds"])
            # missing archive dir -> unavailable with error, no exception
            prev3 = boot_state.load_previous_boot(Path(tmp) / "missing", boots_dir=Path(tmp) / "noboots")
            self.assertFalse(prev3["available"])
            self.assertTrue(prev3["error"])
            self.assertEqual(prev3["bootId"], "")
            self.assertIsNone(prev3["state"])

    def test_record_heartbeat_never_raises_on_unwritable_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            blocker = Path(tmp) / "file"
            blocker.write_text("not a dir", encoding="utf-8")
            # state_dir whose parent is a regular file cannot be created
            result = boot_state.record_heartbeat(blocker / "bootstate", now_ms=1000,
                                                 boot_id_value="b1", kernel_tail_provider=lambda: "x")
            self.assertIn("bootChanged", result)
            self.assertTrue(result["error"])
            self.assertIsInstance(result["previousBootLastState"], (dict, type(None)))

    def test_read_kernel_tail_prefers_dmesg_falls_back_and_caches(self):
        from unittest import mock
        calls = []

        def runner(args, max_lines, timeout=3.0):
            calls.append(list(args))
            if args == ["dmesg"]:
                return "dmesg tail line\n"
            return "journal tail line\n"

        boot_state.clear_kernel_tail_cache()
        with mock.patch.object(boot_state, "_run_tail_command", side_effect=runner):
            text = boot_state.read_kernel_tail(100, now_s=1000.0)
            self.assertEqual(text, "dmesg tail line\n")
            self.assertEqual(calls, [["dmesg"]], "dmesg preferred, journalctl not invoked")
            # cached within KERNEL_TAIL_CACHE_S: no new command run
            text2 = boot_state.read_kernel_tail(100, now_s=1030.0)
            self.assertEqual(text2, "dmesg tail line\n")
            self.assertEqual(len(calls), 1, "cached result reused inside 60 s")
            # after the cache window the command runs again
            boot_state.read_kernel_tail(100, now_s=1061.0)
            self.assertEqual(len(calls), 2)
            # different limit -> separate cache key
            boot_state.read_kernel_tail(50, now_s=1061.0)
            self.assertEqual(len(calls), 3)
            # dmesg restricted (empty output) -> journalctl fallback
            calls.clear()
            boot_state.clear_kernel_tail_cache()

            def restricted(args, max_lines, timeout=3.0):
                calls.append(list(args))
                if args == ["dmesg"]:
                    return ""
                return "journal failed fallback\n"

            with mock.patch.object(boot_state, "_run_tail_command", side_effect=restricted):
                text3 = boot_state.read_kernel_tail(120, now_s=2000.0)
                self.assertEqual(text3, "journal failed fallback\n")
                self.assertEqual([c[0] for c in calls], ["dmesg", "journalctl"])
                self.assertIn("-k", calls[1])
        boot_state.clear_kernel_tail_cache()

    def test_unreadable_proc_helpers_return_empty(self):
        # On non-Linux hosts these paths do not exist; helpers must not raise.
        self.assertIsInstance(boot_state.boot_id(), str)
        value = boot_state.uptime_seconds()
        self.assertTrue(value is None or isinstance(value, float))
        load = boot_state.read_loadavg()
        self.assertEqual(sorted(load), ["fifteen", "five", "one"])
        mem = boot_state.read_mem()
        self.assertEqual(sorted(mem), ["memAvailableKb", "memFreeKb", "swapFreeKb", "swapTotalKb"])
        self.assertTrue(boot_state.read_oom_kill() is None or isinstance(boot_state.read_oom_kill(), int))
        thermal = boot_state.read_thermal_max()
        self.assertTrue(thermal is None or isinstance(thermal, float))
        self.assertIsInstance(boot_state.read_kernel_tail(5), str)


if __name__ == "__main__":
    unittest.main()
