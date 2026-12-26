# -*- coding: utf-8 -*-
"""
v2 القسم 10.2 — الإشعارات: القراءة والرد.
القراءة عبر قارئ إشعارات التطبيق (NotificationReaderService).
الرد: أندرويد يقيد RemoteInput على الجهات الخارجية — ننفذه كأفضل جهد عبر
مسار الرسائل الأساسي (واتساب/رسائل برابط عميق) برقم جهة الاتصال المستخلص
من نص الإشعار، مع خطأ واضح إن لم يُعرف المرسل (قيد 4).
"""
from tools.base import Tool


class GetNotificationsTool(Tool):
    name = "get_notifications"
    description = "قراءة الإشعارات الحالية (الأحدث أولاً)"
    parameters_schema = {"limit": "عدد اختياري"}

    def execute(self, args):
        try:
            limit = max(1, min(int(args.get("limit", 10) or 10), 50))
        except (TypeError, ValueError):
            limit = 10
        try:
            import phone
            res = phone.notifications(limit=limit)
            if not res.get("ok"):
                return {"ok": False, "error": res.get("error", "قارئ الإشعارات غير مفعّل")}
            items = res.get("notifications", [])
            texts = []
            for n in items:
                t = str(n.get("text") or n.get("title") or "").strip()
                if t:
                    texts.append(t)
            return {"ok": True,
                    "detail": "آخر الإشعارات: " + ("؛ ".join(texts[:10]) or "(لا جديد)"),
                    "notifications": items}
        except Exception as e:
            return {"ok": False, "error": "تعذر قراءة الإشعارات: {}".format(e)}


class ReplyNotificationTool(Tool):
    name = "reply_notification"
    description = "الرد على آخر إشعار واتساب/رسائل برقم جهة الاتصال (أفضل جهد)"
    parameters_schema = {"message": "نص الرد", "to": "اسم المرسل (اختياري)"}
    sensitive = True

    def execute(self, args):
        message = str(args.get("message", "")).strip()
        to = str(args.get("to", "")).strip()
        if not message:
            return {"ok": False, "error": "reply_notification يحتاج message"}
        try:
            import phone
            import deep_links
            res = phone.notifications(limit=15)
            if not res.get("ok"):
                return {"ok": False, "error": "قارئ الإشعارات غير مفعّل — فعّله من إعدادات النظام"}
            items = res.get("notifications", []) or []
            sender = to
            if not sender:
                for n in items:
                    pkg = str(n.get("package", ""))
                    title = str(n.get("title") or n.get("text") or "").strip()
                    if "whatsapp" in pkg or "mms" in pkg or "sms" in pkg:
                        # اسم المرسل غالباً أول كلمة من العنوان (بعد إزالة «رسالة من»)
                        for pref in ("رسالة من", "من "):
                            if title.startswith(pref):
                                title = title[len(pref):].strip()
                                break
                        sender = title.split(":", 1)[0].split(" ", 1)[0]
                        break
            if not sender:
                return {"ok": False,
                        "error": "لم أعرف المرسل من الإشعار — أعطني اسمه: reply_notification(to=الاسم)"}
            result = deep_links.execute_whatsapp(sender, message)
            if result.get("ok"):
                return {"ok": True, "detail": "ردّي جاهز في محادثة {} — اضغط إرسال".format(sender)}
            return result
        except Exception as e:
            return {"ok": False, "error": "تعذر الرد: {}".format(e)}


def register(reg):
    reg.append(GetNotificationsTool())
    reg.append(ReplyNotificationTool())
