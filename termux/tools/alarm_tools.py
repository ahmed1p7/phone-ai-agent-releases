# -*- coding: utf-8 -*-
"""v2 القسم 10.2 — المنبه والمؤقت (AlarmClock Intents عبر التطبيق)."""
from tools.base import Tool, phone_action


class SetAlarmTool(Tool):
    name = "set_alarm"
    description = "ضبط منبه لساعة محددة (مثل: نبهني الساعة 7)"
    parameters_schema = {"hour": "0-23", "minute": "0-59", "message": "نص اختياري"}

    def execute(self, args):
        try:
            hour = int(args.get("hour"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "set_alarm يحتاج hour رقمية"}
        minute = int(args.get("minute", 0) or 0)
        res = phone_action("set_alarm", {"hour": hour, "minute": minute,
                                         "message": str(args.get("message", ""))})
        if res.get("ok"):
            res["detail"] = "ضُبط منبه الساعة {:02d}:{:02d}".format(hour, minute)
        return res


class SetTimerTool(Tool):
    name = "set_timer"
    description = "مؤقت بعدد ثوانٍ (مثل: ذكرني بعد 10 دقائق)"
    parameters_schema = {"seconds": "عدد الثواني", "message": "نص اختياري"}

    def execute(self, args):
        try:
            seconds = int(args.get("seconds", 0) or 0)
        except (TypeError, ValueError):
            return {"ok": False, "error": "set_timer يحتاج seconds رقمية"}
        if seconds <= 0 or seconds > 24 * 3600:
            return {"ok": False, "error": "المدة غير منطقية (0-24 ساعة)"}
        res = phone_action("set_timer", {"seconds": seconds,
                                         "message": str(args.get("message", ""))})
        if res.get("ok"):
            res["detail"] = "مؤقت بعد {} ثانية".format(seconds)
        return res


def register(reg):
    reg.append(SetAlarmTool())
    reg.append(SetTimerTool())
