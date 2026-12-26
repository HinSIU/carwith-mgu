"""Build the CarWith Bridge OAP app package."""

import json
from pathlib import Path
import uuid
import xml.etree.ElementTree as ET

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
PACKAGE = json.loads((HERE / "package.json").read_text(encoding="utf-8"))
ID = PACKAGE["name"]
VERSION = PACKAGE["version"]
TITLE = PACKAGE["productName"]
SRC = HERE / "src"


def encode(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def uid(name):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "urn:hin:carwith:" + name))


def ui_metadata(layout):
    state = ET.fromstring(layout).find("container")
    names = {9: "Title", 10: "Status", 22: "Hint", 24: "Author", 25: "Repository"}
    initial_text = {
        9: TITLE,
        10: "v" + VERSION + " 调试版：接收器服务已安装",
        22: "CarWith 连接与导航投影功能正在开发",
        24: "HinSIU",
        25: "github.com/HinSIU/carwith-mgu",
    }
    components = {}
    for component in state.iter("component"):
        number = int(component.attrib["id"])
        properties = {"Visible": {"value": 1, "type": "UInt"}}
        focus = component.find("property[@id='3']")
        if focus is not None:
            properties["Focusable"] = {"value": int(focus.attrib["value"]), "type": "UInt"}
        rows = [{"Text": {"value": initial_text.get(number, ""), "type": "Text"}}]
        components[str(number)] = {
            "type": component.attrib["type"],
            "name": names.get(number, "Field" + str(number)),
            "properties": properties,
            "rows": rows,
        }
    return {
        "schemaVersion": "1.3.0",
        "containers": {
            state.attrib["id"]: {
                "type": "state",
                "name": "CarWithBridge",
                "components": components,
            }
        },
    }


def package():
    layout = (SRC / "wireless.xml").read_bytes()
    manifest = {
        "name": ID,
        "version": VERSION,
        "productName": TITLE,
        "private": True,
        "description": "BMW MGU CarWith 无线接收与导航投影界面",
        "author": "HinSIU",
        "license": "GPL-3.0-only",
        "main": "javascript/app.js",
        "engines": {"node": ">=8.7.0"},
        "mguLocalOnly": True,
        "mguHmi": PACKAGE["mguHmi"],
        "oapAppSettings": {
            "maxDiskUsage": 20971520,
            "cpuLimit": 20,
            "memoryThresholdKB": 65536,
            "priority": "PRIO_LOW",
            "visibility": "FOREGROUND",
            "latencyClass": "FOREGROUND",
            "loggingId": "CWBR",
            "userLoginRequired": False,
            "backgroundPriority": 200,
            "someipManifest": "manifest.json",
        },
        "files": [
            "package.json",
            "config",
            "javascript",
            "manifest.json",
            "permissions.json",
            "npm-shrinkwrap.json",
            "rhmiData",
            "LICENSE",
            "THIRD_PARTY_NOTICES.md",
        ],
    }
    entry = {
        "name": "CARWITH_BRIDGE_ENTRY",
        "uuid": uid("entry"),
        "textId": "SID_CARWITH_BRIDGE",
        "icon": "carwith.png",
        "insertionStateId": 20974,
        "insertionFocusId": 2,
        "insertionMode": "INSERT_BELOW",
        "insertionOrder": 0,
        "insertionPriority": 0,
        "previewType": "NONE",
        "bookmarkable": False,
        "private": False,
        "appearance": "DEFAULT",
        "isGroupHeader": False,
        "insertionGroup": 0,
    }
    application = {
        "schemaVersion": "1.3.0",
        "application": {
            "uuid": uid("app"),
            "type": "OnlineApp",
            "name": ID,
            "vendor": "HinSIU",
            "version": VERSION,
            "defaultLanguage": "en_GB",
            "stringBundleUuid": uid("strings"),
            "resourceBundleUuid": uid("resources"),
            "entryPoints": [entry],
            "uiDescriptions": [
                {
                    "applicationFilePath": "./uiDescriptions/ID7/application.xml",
                    "uiDescriptionFilePath": "./uiDescriptions/ID7/uiDescription.json",
                    "hmi": ["ID7"],
                }
            ],
            "variantGroups": [
                {
                    "stringsPath": "./variantGroups/Common/texts",
                    "resourcesPath": "./variantGroups/Common/images",
                    "hmi": PACKAGE["mguHmi"],
                    "brands": ["BMW"],
                }
            ],
        },
    }
    files = {
        "LICENSE": (ROOT / "LICENSE").read_bytes(),
        "THIRD_PARTY_NOTICES.md": (ROOT / "THIRD_PARTY_NOTICES.md").read_bytes(),
        "package.json": encode(manifest),
        "manifest.json": (HERE / "platform" / "manifest.json").read_bytes(),
        "permissions.json": (HERE / "platform" / "permissions.json").read_bytes(),
        "npm-shrinkwrap.json": encode({"name": ID, "version": VERSION, "lockfileVersion": 1}),
        "config/base.json": encode({"rhmiLoadingEnabled": True, "entryPointLoadingEnabled": True,
                                    "joynrLoadingEnabled": False}),
        "rhmiData/application.json": encode(application),
        "rhmiData/uiDescriptions/ID7/application.xml": layout,
        "rhmiData/uiDescriptions/ID7/uiDescription.json": encode(ui_metadata(layout)),
        "rhmiData/variantGroups/Common/images/carwith.png": (SRC / "carwith.png").read_bytes(),
        "javascript/app.js": (SRC / "app.js").read_bytes(),
    }
    for lang in ("en_GB", "zh_CN", "zh_TW"):
        files["rhmiData/variantGroups/Common/texts/" + lang + ".json"] = encode({"SID_CARWITH_BRIDGE": TITLE})
    return files


if __name__ == "__main__":
    print(json.dumps({"id": ID, "version": VERSION, "title": TITLE}))
