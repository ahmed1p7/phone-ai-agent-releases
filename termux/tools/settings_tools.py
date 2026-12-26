# -*- coding: utf-8 -*-
"""
v2 القسم 10.2 — الإعدادات: تبديل الواي فاي/البلوتوث.
ملاحظة Android 14: التبديل المباشر محظور على التطبيقات العادية —
الأداة تفتح لوحة الإعدادات المخصصة مباشرة (Settings.Panel) فيضغط
المستخدم زر التبديل بنفسه — ورسالة واضحة إن رفض النظام (قيد 4).
"""
from tools.base import Tool, phone_action

_PANELS = {"wifi": "internet", "internet": "internet",
           "bluetooth": "bluetooth", "بلوتوث": "bluetooth", "البلوتوث": "bluetooth",
           "الواي فاي": "internet", "واي فاي": "internet"}


class ToggleWifiTool(Tool):
    name = "toggle_wifi"
    description = "فتح لوحة إعدادات الواي فاي (التبديل المباشر محظور في أندرويد 14)"
    parameters_schema = {}
    sensitive = True

    def execute(self, args):
        res = phone_action("open_settings_panel", {"panel": "internet"})
        if res.get("ok"):
            res["detail"] = "فتحت لوحة الواي فاي — اضغط زر التبديل (أندرويد 14 لا يسمح لي بالتبديل المباشر)"
        return res


class ToggleBluetoothTool(Tool):
    name = "toggle_bluetooth"
    description = "فتح لوحة إعدادات البلوتوث (التبديل المباشر محظور في أندرويد 14)"
    parameters_schema = {}
    sensitive = True

    def execute(self, args):
        res = phone_action("open_settings_panel", {"panel": "bluetooth"})
        if res.get("ok"):
            res["detail"] = "فتحت لوحة البلوتوث — اضغط زر التبديل بنفسك"
        return res


def register(reg):
    reg.append(ToggleWifiTool())
    reg.append(ToggleBluetoothTool())
