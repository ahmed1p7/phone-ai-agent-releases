# -*- coding: utf-8 -*-
"""v2 القسم 10.2 — أدوات الجهاز: البطارية، الكشاف، الحافظة، الموقع."""
import json

from tools.base import Tool, run_termux, phone_action


class BatteryTool(Tool):
    name = "get_battery_status"
    description = "حالة البطارية (النسبة، الشحن، الحرارة، المصدر)"
    parameters_schema = {}
    requires_permission = None

    def execute(self, args):
        r = run_termux(["termux-battery-status"], timeout=10)
        if not r["ok"]:
            # احتياط عبر التطبيق (BatteryManager) ثم خطأ واضح
            res = phone_action("battery", {})
            if res.get("ok"):
                return res
            return {"ok": False, "error": r["error"]}
        try:
            data = json.loads(r["stdout"])
            pct = int(data.get("percentage", 0) or 0)
            status = data.get("status", "")
            return {"ok": True, "detail": "البطارية {}% — {}".format(pct, status),
                    "battery": data}
        except Exception as e:
            return {"ok": False, "error": "قراءة البطارية فشلت: {}".format(e)}


class TorchTool(Tool):
    name = "toggle_torch"
    description = "تشغيل/إطفاء الكشاف (المصباح)"
    parameters_schema = {"state": "on|off"}
    sensitive = True

    def execute(self, args):
        state = "on" if str(args.get("state", "on")).lower() in ("on", "1", "true", "شغل") else "off"
        r = run_termux(["termux-torch", state], timeout=10)
        if r["ok"]:
            return {"ok": True, "detail": "الكشاف " + ("يعمل" if state == "on" else "أُطفئ")}
        # احتياط: التطبيق عبر CameraManager.setTorchMode
        res = phone_action("torch", {"state": state})
        if res.get("ok"):
            return res
        return {"ok": False, "error": r["error"]}


class ClipboardGetTool(Tool):
    name = "get_clipboard"
    description = "قراءة نص الحافظة الحالي"

    parameters_schema = {}

    def execute(self, args):
        r = run_termux(["termux-clipboard-get"], timeout=10)
        if not r["ok"]:
            res = phone_action("clipboard_get", {})
            if res.get("ok"):
                return res
            return {"ok": False, "error": r["error"]}
        text = r["stdout"].rstrip("\n")
        return {"ok": True, "detail": "في الحافظة: " + (text or "(فارغة)"),
                "text": text}


class ClipboardSetTool(Tool):
    name = "set_clipboard"
    description = "كتابة نص إلى الحافظة"
    parameters_schema = {"text": "النص"}
    sensitive = False

    def execute(self, args):
        text = str(args.get("text", ""))
        if not text:
            return {"ok": False, "error": "set_clipboard يحتاج text"}
        r = run_termux(["termux-clipboard-set", text], timeout=10)
        if r["ok"]:
            return {"ok": True, "detail": "نُسخ إلى الحافظة"}
        res = phone_action("clipboard_set", {"text": text})
        if res.get("ok"):
            return res
        return {"ok": False, "error": r["error"]}


class LocationTool(Tool):
    name = "get_location"
    description = "الموقع الحالي (أفضل جهد عبر الشبكة)"
    parameters_schema = {}
    requires_permission = "ACCESS_COARSE_LOCATION"

    def execute(self, args):
        r = run_termux(["termux-location", "-p", "network"], timeout=30)
        if not r["ok"]:
            return {"ok": False, "error": r["error"] + " — أو فعّل صلاحية الموقع لـTermux:API"}
        try:
            data = json.loads(r["stdout"])
            lat = data.get("latitude")
            lon = data.get("longitude")
            if lat is None or lon is None:
                return {"ok": False, "error": "لم يصل الموقع — تأكد من تفعيل خدمة الموقع"}
            return {"ok": True, "detail": "موقعك الآن ({:.4f}, {:.4f})".format(lat, lon),
                    "location": data}
        except Exception as e:
            return {"ok": False, "error": "قراءة الموقع فشلت: {}".format(e)}


def register(reg):
    reg.append(BatteryTool())
    reg.append(TorchTool())
    reg.append(ClipboardGetTool())
    reg.append(ClipboardSetTool())
    reg.append(LocationTool())
