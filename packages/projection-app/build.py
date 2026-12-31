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


def _title(cid, text):
    return {"id": cid, "kind": "title", "text": text, "name": "Title"}


def _label(cid, name, text):
    return {"id": cid, "kind": "label", "text": text, "name": name}


def _text(cid, name, text=""):
    return {"id": cid, "kind": "text", "text": text, "name": name}


def _row(cid, name, left, right=""):
    return {"id": cid, "kind": "row", "name": name, "left": left, "right": right}


def _list(cid, name):
    return {"id": cid, "kind": "row", "name": name, "left": "", "right": "", "list": True}


def _button(cid, name, text):
    return {"id": cid, "kind": "button", "name": name, "text": text}


def _picture(cid, name):
    return {"id": cid, "kind": "picture", "name": name}


UI_STATES = [
    {
        "id": 1, "name": "ST_CarWith_Main", "parent": None, "title": "CarWith 连接",
        "groups": (101, 102),
        "components": [
            _title(10, "CarWith 连接"),
            _label(11, "homeStatus", "CarWith 未连接"),
            _label(12, "homeSub", "手机热点：未连接"),
            _row(13, "homePrimary", "连接 CarWith", "手机热点内发现并连接"),
            _row(14, "homeWifi", "Wi-Fi 设置", "未连接 ›"),
            _row(15, "homeDebug", "手机调试", "接口已关闭 ›"),
            _text(16, "homeNote", ""),
            _row(17, "homeDisplay", "显示设置", "媒体开 · 顶部开 · BC开 ›"),
        ],
    },
    {
        "id": 2, "name": "ST_CarWith_Wifi", "parent": 1, "title": "Wi-Fi 设置",
        "groups": (201, 202),
        "components": [
            _title(20, "Wi-Fi 设置"),
            _label(21, "wifiStatus", "Wi-Fi 不可用"),
            _text(22, "wifiNote", ""),
            _row(23, "wifiPower", "Wi-Fi", "关"),
            _row(24, "wifi5", "允许 5 GHz", "关"),
            _button(25, "wifiScan", "扫描网络"),
            _label(26, "wifiListHeader", "可用网络"),
            _list(27, "wifiList"),
            _text(28, "wifiEmpty", "未发现网络，请点击“扫描网络”"),
            _row(29, "wifiForget", "忘记已保存网络", "管理 ›"),
        ],
    },
    {
        "id": 3, "name": "ST_CarWith_Forget", "parent": 2, "title": "忘记已保存网络",
        "groups": (301, 302),
        "components": [
            _title(30, "忘记已保存网络"),
            _label(31, "forgetStatus", "已保存网络 共 0 个"),
            _text(32, "forgetNote", "点击网络即可忘记其保存的配置"),
            _list(33, "forgetList"),
            _text(34, "forgetEmpty", "暂无已保存网络"),
        ],
    },
    {
        "id": 4, "name": "ST_CarWith_Debug", "parent": 1, "title": "手机调试",
        "groups": (401, 402),
        "components": [
            _title(40, "手机调试"),
            _label(41, "debugStatus", "调试接口 已关闭"),
            _label(42, "debugSub", "手机热点：未连接，请先连接手机热点"),
            _text(43, "debugNote", ""),
            _row(44, "debugToggle", "调试接口", "关"),
            _row(45, "debugPort", "端口", "8787 · 修改"),
            _row(46, "debugAddress", "访问地址", "--"),
            _picture(52, "debugQr"),
            _label(47, "debugApiHeader", "只读接口"),
            _row(48, "debugApiStatus", "/api/status", "服务与连接状态"),
            _row(49, "debugApiDebug", "/api/debug", "调试数据汇总"),
            _row(50, "debugApiLogs", "/api/logs?lines=100", "最近服务日志"),
            _text(51, "debugHint", "手机可扫描二维码打开调试页；同一手机热点下的电脑可直接访问访问地址（默认关闭，重启车机后关闭；只读、不写入）"),
        ],
    },
    {
        "id": 5, "name": "ST_CarWith_Display", "parent": 1, "title": "显示设置",
        "groups": (501, 502),
        "components": [
            _title(60, "显示设置"),
            _label(61, "displayStatus", "显示区域 2/2 已开启"),
            _text(62, "displayNote", "关闭后对应区域恢复原厂显示；设置会保存到车机配置"),
            _row(63, "displayMedia", "中央媒体区", "开"),
            _row(64, "displayPanel", "扩展区", "开"),
            _row(65, "displayXviewY", "xView 垂直位置", "22 · 旋钮调整"),
            _row(66, "displayXviewInput", "xView 精确输入", "22 · 输入"),
            _text(67, "displayHint", "扩展区（顶部 xView 与 BC 功能卡）共用同一 panel 区域；xView 固定在仪表顶部，可调 8-120（默认 22），用旋钮调整或精确输入；HUD 导航/底部 ETA 默认关闭，hudProfile 与 etaClusterY 为配置文件项（不经 UI）"),
            _row(68, "displayHud", "HUD 导航", "关"),
            _row(69, "displayHudShowLanes", "HUD 车道", "开"),
            _row(70, "displayHudGoalHint", "目标预告", "开"),
            _row(71, "displayEtaOnCluster", "底部 ETA", "关"),
            _row(72, "displayEtaShowEstimate", "ETA 估算", "关"),
        ],
    },
]

WIDGETS = {
    "title": None,
    "label": "LT_Label_1Row",
    "text": "LT_Label_4Row_1TextDyn",
    "row": "LT_Button_1Row_2Col7030_2Text",
    "button": "LT_Button_1Row",
    "picture": "LT_Label_1Graphic_Scalable",
}


def render_layout(states=None):
    """Render the ID7 RHMI application.xml for the four-page UI."""
    states = states or UI_STATES
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<application>"]
    for state in states:
        lines.append('  <container id="%d" type="state" widget="LT_State_Wide">' % state["id"])
        if state["parent"] is not None:
            lines.append('    <property id="9" value="%d"/>' % state["parent"])
        title_group, list_group = state["groups"]
        lines.append('    <layoutGroup id="%d" name="Titlebar">' % title_group)
        lines.append('      <component id="%d" type="title">' % state["components"][0]["id"])
        lines.append('        <property id="2" value="1"/>')
        lines.append("      </component>")
        lines.append("    </layoutGroup>")
        lines.append('    <layoutGroup id="%d" name="List">' % list_group)
        lines.append('      <property id="3" value="1"/>')
        for comp in state["components"][1:]:
            kind = comp["kind"]
            widget = WIDGETS[kind]
            # HMI component types: title / button / label only. "text" and
            # "picture" entries are both rendered as label widgets; writing
            # type="text" in application.xml makes the HMI reject the state.
            ctype = "button" if kind in ("button", "row") else "label"
            tag = '      <component id="%d" type="%s"%s>' % (
                comp["id"], ctype, (' widget="%s"' % widget) if widget else "")
            lines.append(tag)
            lines.append('        <property id="2" value="1"/>')
            if kind in ("button", "row"):
                lines.append('        <property id="3" value="3"/>')
            else:
                lines.append('        <property id="3" value="0"/>')
            lines.append("      </component>")
        lines.append("    </layoutGroup>")
        lines.append("  </container>")
    lines.append("</application>")
    return ("\n".join(lines) + "\n").encode("utf-8")


def build_ui_description(states=None):
    """Build uiDescription.json rows/cells used by the ID7 HMI."""
    states = states or UI_STATES
    containers = {}
    for state in states:
        components = {}
        for comp in state["components"]:
            kind = comp["kind"]
            if kind == "title":
                name = state["name"] + "_Title"
                ctype = "title"
                properties = {"Visible": {"value": 1, "type": "UInt"}}
                rows = [{"Text": {"value": comp["text"], "type": "Text"}}]
            elif kind == "button":
                name = comp["name"]
                ctype = "button"
                properties = {
                    "Visible": {"value": 1, "type": "UInt"},
                    "Focusable": {"value": 3, "type": "UInt"},
                }
                rows = [{"Text": {"value": comp["text"], "type": "Text"}}]
            elif kind == "row":
                name = comp["name"]
                ctype = "button"
                properties = {
                    "Visible": {"value": 1, "type": "UInt"},
                    "Focusable": {"value": 3, "type": "UInt"},
                }
                rows = [{
                    "Text1stCol": {"value": comp.get("left", ""), "type": "Text"},
                    "Text2ndCol": {"value": comp.get("right", ""), "type": "Text"},
                }]
            elif kind == "picture":
                name = comp["name"]
                ctype = "label"
                properties = {
                    "Visible": {"value": 1, "type": "UInt"},
                    "Focusable": {"value": 0, "type": "UInt"},
                }
                rows = [{}]
            else:
                name = comp["name"]
                ctype = "label"
                properties = {
                    "Visible": {"value": 1, "type": "UInt"},
                    "Focusable": {"value": 0, "type": "UInt"},
                }
                rows = [{"Text": {"value": comp.get("text", ""), "type": "Text"}}]
            components[str(comp["id"])] = {
                "type": ctype,
                "name": name,
                "properties": properties,
                "rows": rows,
            }
        container = {"type": "state", "name": state["name"], "components": components}
        if state["parent"] is not None:
            container["properties"] = {"ParentState": {"value": state["parent"], "type": "UInt"}}
        containers[str(state["id"])] = container
    return {"schemaVersion": "1.3.0", "containers": containers}


def component_names(description=None):
    description = description or build_ui_description()
    return sorted(
        comp["name"]
        for container in description["containers"].values()
        for comp in container["components"].values()
    )


def package():
    layout = render_layout()
    description = encode(build_ui_description())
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
        "dependencies": {"oap-sdk": "24.10.2"},
        "oapAppSettings": {
            "maxDiskUsage": 26214400,
            "cpuLimit": 30,
            "memoryThresholdKB": 131072,
            "priority": "PRIO_MEDIUM",
            "visibility": "FOREGROUND",
            "latencyClass": "FOREGROUND",
            "loggingId": "CWBR",
            "userLoginRequired": False,
            "backgroundPriority": 150,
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
        "name": "CARWITH_PROJECTION_ENTRY",
        "uuid": uid("entry"),
        "textId": "SID_CARWITH_BRIDGE",
        "icon": "carwith.png",
        "insertionStateId": 20974,
        "insertionFocusId": 2,
        "insertionMode": "INSERT_BELOW",
        "insertionOrder": 0,
        "insertionPriority": 0,
        "previewType": "NONE",
        "bookmarkable": True,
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
            "defaultLanguage": "zh_CN",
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
        "rhmiData/uiDescriptions/ID7/uiDescription.json": description,
        "rhmiData/variantGroups/Common/images/carwith.png": (SRC / "carwith.png").read_bytes(),
        "javascript/app.js": (SRC / "app.js").read_bytes(),
        "javascript/ui_model.js": (SRC / "ui_model.js").read_bytes(),
        "javascript/speller.js": (SRC / "speller.js").read_bytes(),
        "javascript/qr_png.js": (SRC / "qr_png.js").read_bytes(),
        "javascript/qrcodegen.js": (SRC / "qrcodegen.js").read_bytes(),
    }
    for lang in ("en_GB", "zh_CN", "zh_TW"):
        files["rhmiData/variantGroups/Common/texts/" + lang + ".json"] = encode({"SID_CARWITH_BRIDGE": TITLE})
    return files


if __name__ == "__main__":
    print(json.dumps({"id": ID, "version": VERSION, "title": TITLE}))
