import importlib.util
import json
from pathlib import Path
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
APP_DIR = ROOT / "packages" / "projection-app"
SPEC = importlib.util.spec_from_file_location("carwith_projection_build", APP_DIR / "build.py")
app_build = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(app_build)


class AppUiBuildTests(unittest.TestCase):
    def test_layout_has_four_states_and_unique_ids(self):
        layout = app_build.render_layout()
        root = ET.fromstring(layout)
        containers = root.findall("container")
        self.assertEqual([c.attrib["id"] for c in containers], ["1", "2", "3", "4", "5"])
        self.assertEqual([c.attrib.get("widget") for c in containers], ["LT_State_Wide"] * 5)
        self.assertEqual([c.attrib["id"] for c in containers if c.find("property[@id='9']") is not None], ["2", "3", "4", "5"])
        parents = {c.attrib["id"]: (c.find("property[@id='9']").attrib["value"] if c.find("property[@id='9']") is not None else None)
                   for c in containers}
        self.assertEqual(parents, {"1": None, "2": "1", "3": "2", "4": "1", "5": "1"})

        ids = []
        for c in containers:
            ids.append(c.attrib["id"])
            for group in c.findall("layoutGroup"):
                ids.append(group.attrib["id"])
            for comp in c.iter("component"):
                ids.append(comp.attrib["id"])
        self.assertEqual(len(ids), len(set(ids)), "container/layoutGroup/component ids must be unique")
        self.assertIn("LT_Button_1Row_2Col7030_2Text", layout.decode("utf-8"))
        self.assertIn("LT_Button_1Row", layout.decode("utf-8"))
        self.assertIn("LT_Label_4Row_1TextDyn", layout.decode("utf-8"))
        # Every non-button component in application.xml must be type="label"
        # (or type="title"); the HMI has no component type "text"/"picture".
        xml_text = layout.decode("utf-8")
        self.assertNotIn('type="text"', xml_text)
        self.assertNotIn('type="picture"', xml_text)
        self.assertIn('id="16" type="label" widget="LT_Label_4Row_1TextDyn"', xml_text)
        self.assertIn('id="52" type="label" widget="LT_Label_1Graphic_Scalable"', xml_text)

    def test_ui_description_names_and_initial_values(self):
        description = app_build.build_ui_description()
        self.assertEqual(description["schemaVersion"], "1.3.0")
        containers = description["containers"]
        self.assertEqual(containers["1"]["name"], "ST_CarWith_Main")
        self.assertNotIn("properties", containers["1"])
        self.assertEqual(containers["2"]["properties"]["ParentState"]["value"], 1)
        self.assertEqual(containers["3"]["properties"]["ParentState"]["value"], 2)
        self.assertEqual(containers["4"]["properties"]["ParentState"]["value"], 1)
        names = set(app_build.component_names(description))
        expected = {
            "homeStatus", "homeSub", "homePrimary", "homeWifi", "homeDebug", "homeNote", "homeDisplay",
            "wifiStatus", "wifiNote", "wifiPower", "wifi5", "wifiScan", "wifiListHeader",
            "wifiList", "wifiEmpty", "wifiForget",
            "forgetStatus", "forgetNote", "forgetList", "forgetEmpty",
            "debugStatus", "debugSub", "debugNote", "debugToggle", "debugPort", "debugAddress", "debugQr",
            "debugApiHeader", "debugApiStatus", "debugApiDebug", "debugApiLogs", "debugHint",
            "displayStatus", "displayNote", "displayMedia", "displayPanel", "displayXviewY", "displayXviewInput",
            "displayHud", "displayHudShowLanes", "displayHudGoalHint", "displayEtaOnCluster", "displayEtaShowEstimate",
            "displayHint",
        }
        self.assertTrue(expected.issubset(names), sorted(expected - names))
        comps = {}
        for container in containers.values():
            comps.update(container["components"])
        for cid, name in (("68", "displayHud"), ("69", "displayHudShowLanes"), ("70", "displayHudGoalHint"),
                          ("71", "displayEtaOnCluster"), ("72", "displayEtaShowEstimate")):
            self.assertEqual(comps[cid]["name"], name)
            self.assertEqual(comps[cid]["type"], "button")
        self.assertEqual(comps["68"]["rows"][0]["Text1stCol"]["value"], "HUD 导航")
        self.assertEqual(comps["68"]["rows"][0]["Text2ndCol"]["value"], "关")
        self.assertEqual(comps["71"]["rows"][0]["Text1stCol"]["value"], "底部 ETA")
        self.assertIn("hudProfile", comps["67"]["rows"][0]["Text"]["value"])
        self.assertIn("etaClusterY", comps["67"]["rows"][0]["Text"]["value"])
        self.assertEqual(comps["13"]["rows"][0]["Text1stCol"]["value"], "连接 CarWith")
        self.assertEqual(comps["27"]["type"], "button")
        self.assertEqual(comps["27"]["rows"][0]["Text1stCol"]["value"], "")
        self.assertEqual(comps["25"]["type"], "button")
        self.assertEqual(comps["25"]["rows"][0]["Text"]["value"], "扫描网络")
        self.assertEqual(comps["16"]["properties"]["Focusable"]["value"], 0)
        self.assertEqual(comps["13"]["properties"]["Focusable"]["value"], 3)
        self.assertEqual(comps["52"]["type"], "label")
        self.assertEqual(comps["52"]["name"], "debugQr")
        self.assertEqual(comps["52"]["rows"], [{}])
        self.assertEqual(comps["52"]["properties"]["Visible"]["value"], 1)
        self.assertIn('id="52" type="label" widget="LT_Label_1Graphic_Scalable"', app_build.render_layout().decode("utf-8"))
        for container in containers.values():
            for comp in container["components"].values():
                self.assertEqual(set(comp["properties"]), {"Visible", "Focusable"} if comp["type"] != "title" else {"Visible"})

    def test_wireless_xml_source_matches_generated_layout(self):
        self.assertEqual((APP_DIR / "src" / "wireless.xml").read_bytes(), app_build.render_layout())

    def test_package_contains_app_script_model_and_chinese_ui(self):
        files = app_build.package()
        self.assertIn("javascript/app.js", files)
        self.assertIn("javascript/ui_model.js", files)
        self.assertIn("javascript/speller.js", files)
        self.assertIn("javascript/qr_png.js", files)
        self.assertIn("javascript/qrcodegen.js", files)
        application = json.loads(files["rhmiData/application.json"].decode("utf-8"))
        self.assertEqual(application["application"]["defaultLanguage"], "zh_CN")
        self.assertIn("同一手机热点下的电脑可直接访问访问地址", files["rhmiData/uiDescriptions/ID7/uiDescription.json"].decode("utf-8"))
        self.assertIn("/run/carwith-ui.sock", files["javascript/app.js"].decode("utf-8"))
        self.assertIn("POLL_MS = 1000", files["javascript/app.js"].decode("utf-8"))


if __name__ == "__main__":
    unittest.main()
