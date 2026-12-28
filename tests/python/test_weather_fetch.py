import importlib.util
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
MODULE_PATH = ROOT / "packages" / "receiver-tool" / "payload" / "cluster" / "weather_fetch.py"
SPEC = importlib.util.spec_from_file_location("carwith_weather_fetch", MODULE_PATH)
weather = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(weather)


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class WeatherFetchTests(unittest.TestCase):
    def test_config_defaults_custom_values_and_invalid_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            cfg = weather.read_config(str(Path(tmp) / "missing.json"))
            self.assertEqual(cfg, {"enabled": True, "latitude": 31.2304, "longitude": 121.4737, "location": ""})

            path = Path(tmp) / "weather.json"
            path.write_text(json.dumps({
                "enabled": False, "latitude": 39.9042, "longitude": 116.4074, "location": "北京",
            }), encoding="utf-8")
            cfg = weather.read_config(str(path))
            self.assertFalse(cfg["enabled"])
            self.assertAlmostEqual(cfg["latitude"], 39.9042)
            self.assertAlmostEqual(cfg["longitude"], 116.4074)
            self.assertEqual(cfg["location"], "北京")

            path.write_text(json.dumps({"latitude": "bad", "longitude": None}), encoding="utf-8")
            cfg = weather.read_config(str(path))
            self.assertEqual((cfg["latitude"], cfg["longitude"]), (weather.DEFAULT_LAT, weather.DEFAULT_LON))

            path.write_text("not json", encoding="utf-8")
            self.assertTrue(weather.read_config(str(path))["enabled"])

    def test_fetch_maps_wmo_codes_and_rejects_missing_code(self):
        seen = {}

        def fake_urlopen(request, timeout):
            seen["url"] = request.full_url
            seen["timeout"] = timeout
            return FakeResponse(json.dumps({"current": {"weather_code": 2}}).encode("utf-8"))

        with mock.patch.object(weather.urllib.request, "urlopen", side_effect=fake_urlopen):
            info = weather.fetch(31.2304, 121.4737, timeout=7)
        self.assertEqual(info, {"code": 2, "text": "多云", "icon": "partly"})
        self.assertIn("latitude=31.2304", seen["url"])
        self.assertIn("longitude=121.4737", seen["url"])
        self.assertIn("current=weather_code", seen["url"])
        self.assertEqual(seen["timeout"], 7)

        with mock.patch.object(weather.urllib.request, "urlopen",
                               return_value=FakeResponse(b'{"current": {}}')):
            with self.assertRaises(ValueError):
                weather.fetch(0, 0)
        self.assertEqual(weather.WEATHER[0], ("晴", "sunny"))
        self.assertEqual(weather.WEATHER[95], ("雷阵雨", "thunder"))

    def test_main_writes_snapshot_and_disabled_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out = tmp / "run" / "weather.json"
            cfg = tmp / "weather.json"
            cfg.write_text(json.dumps({"enabled": True, "location": "上海"}), encoding="utf-8")
            with mock.patch.object(weather, "fetch", return_value={"code": 1, "text": "晴间多云", "icon": "partly"}):
                self.assertEqual(weather.main(["--config", str(cfg), "--out", str(out)]), 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(data["enabled"])
            self.assertEqual(data["text"], "晴间多云")
            self.assertEqual(data["icon"], "partly")
            self.assertEqual(data["location"], "上海")
            self.assertEqual(data["code"], 1)
            self.assertIsInstance(data["updatedAt"], int)

            cfg.write_text(json.dumps({"enabled": False}), encoding="utf-8")
            with mock.patch.object(weather, "fetch", side_effect=AssertionError("must not fetch when disabled")):
                self.assertEqual(weather.main(["--config", str(cfg), "--out", str(out)]), 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(data["enabled"])
            self.assertEqual(data["text"], "--")

    def test_stdout_mode_prints_full_snapshot_without_touching_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out = tmp / "run" / "weather.json"
            cfg = tmp / "weather.json"
            cfg.write_text(json.dumps({"enabled": True, "latitude": 39.9, "longitude": 116.4, "location": "北京"}), encoding="utf-8")
            stdout = io.StringIO()
            with mock.patch.object(weather, "fetch", return_value={"code": 2, "text": "多云", "icon": "partly"}), \
                    mock.patch("sys.stdout", stdout):
                self.assertEqual(weather.main(["--config", str(cfg), "--out", str(out), "--stdout"]), 0)
            snapshot = json.loads(stdout.getvalue().strip())
            self.assertTrue(snapshot["enabled"])
            self.assertEqual(snapshot["text"], "多云")
            self.assertEqual(snapshot["location"], "北京")
            self.assertFalse(out.exists())
            # Disabled config still emits a disabled snapshot for the caller to cache.
            cfg.write_text(json.dumps({"enabled": False}), encoding="utf-8")
            stdout = io.StringIO()
            with mock.patch("sys.stdout", stdout):
                self.assertEqual(weather.main(["--config", str(cfg), "--out", str(out), "--stdout"]), 0)
            self.assertFalse(json.loads(stdout.getvalue().strip())["enabled"])

    def test_failed_fetch_keeps_previous_cache(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            out = tmp / "weather.json"
            out.write_text('{"enabled":true,"text":"晴"}\n', encoding="utf-8")
            cfg = tmp / "weather.json"
            with mock.patch.object(weather, "fetch", side_effect=OSError("offline")):
                self.assertEqual(weather.main(["--config", str(cfg), "--out", str(out)]), 1)
            self.assertEqual(json.loads(out.read_text(encoding="utf-8"))["text"], "晴")
            self.assertEqual(list(tmp.glob(".weather-*")), [])


if __name__ == "__main__":
    unittest.main()
