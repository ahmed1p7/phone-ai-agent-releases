# -*- coding: utf-8 -*-
"""
أدوات إيكو المساعدة (M7D) — كلها محلية تماماً عبر Termux:API:
- البطارية (termux-battery-status) — «كم البطارية؟»
- الشبكة (termux-wifi-connectioninfo) — «وش الواي فاي؟»
- الوقت — «كم الساعة؟»
- تذكير/إشعار لنفسك (termux-notification) — «ذكرني ...»
- فتح رابط (termux-open-url) — «افتح youtube.com»
- قراءة الرسائل (termux-sms-list) — «اقرأ الرسائل» (يلزم إذن SMS من Termux:API
  + تأكيد إلزامي قبل القراءة — المرسل ونص مختصر فقط، بلا أرشفة).

كل صيغ النص نقية (تُختبر بلا هاتف)، والتنفيذ عبر ثنائيات Termux عند توفرها.
"""
import datetime
import json
import re
import shutil
import subprocess

import planner

_STATUS_AR = {
    "charging": "تُشحن الآن",
    "full": "مكتملة",
    "discharging": "تفرغ",
    "not charging": "غير شاحنة",
}


def _run(cmd, timeout=10):
    """تنفيذ ثنائي Termux والرجوع بمخرجاته — None عند الغياب/الخطأ"""
    if not shutil.which(cmd[0]):
        return None
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (out.stdout or "").strip() or None
    except Exception:
        return None


# ---------------- الصيغ النقية (تُختبر) ----------------

def format_battery(data):
    """من JSON البطارية إلى جملة عربية — دالة نقية"""
    try:
        pct = data.get("percentage")
        if pct is None:
            return None
        status = _STATUS_AR.get(str(data.get("status", "")).lower(), "")
        out = "البطارية {}%".format(int(pct))
        if status:
            out += " " + status
        return out
    except Exception:
        return None


def format_wifi(data):
    """من JSON الواي فاي إلى جملة عربية — دالة نقية"""
    try:
        ssid = data.get("ssid") or data.get("SSID") or ""
        if not ssid:
            return "الشبكة غير معروفة أو الواي فاي مطفأ."
        out = "متصل بشبكة " + str(ssid)
        speed = data.get("speed")
        if speed:
            out += " بسرعة {}Mbps".format(speed)
        rssi = data.get("rssi")
        if rssi is not None and int(rssi) < -80:
            out += " (إشارة ضعيفة)"
        return out
    except Exception:
        return "تعذر قراءة حالة الشبكة."


def format_time(now=None):
    """الوقت الحالي بصيغة عربية — دالة نقية"""
    dt = now or datetime.datetime.now()
    hour = dt.hour
    session = "صباحاً" if hour < 12 else ("مساءً" if hour < 19 else "ليلاً")
    h12 = hour % 12 or 12
    return "الساعة {:02d}:{:02d} {}".format(h12, dt.minute, session)


def sms_summary(items, limit=3):
    """تلخيص الرسائل: المرسل ونص مختصر — دالة نقية (بلا أرقام كاملة؟ الرقم مقنّع)"""
    if not items:
        return "لا رسائل مقروءة."
    out = []
    for m in items[:limit]:
        number = str(m.get("number", ""))
        masked = number[:4] + "****" + number[-2:] if len(number) > 6 else number
        body = re.sub(r"\s+", " ", str(m.get("text", ""))).strip()[:60]
        out.append("من {}: {}".format(masked, body))
    extra = "" if len(items) <= limit else "، و{} رسائل أخرى".format(len(items) - limit)
    return "{} رسالة: ".format(len(items)) + "؛ ".join(out) + extra


def notifications_summary(items, limit=5, is_protected=None):
    """
    M7E — تلخيص الإشعارات (دالة نقية):
    آخر الإشعارات مع اسم التطبيق وعنوانه — إشعارات التطبيقات المحروسة
    (بنك/محفظة — قد تحمل رموز تحقق) تُحجب نصوصها وتظهر «أُخفي محتواه».
    """
    if not items:
        return "لا إشعارات جديدة."
    is_protected = is_protected or (lambda pkg: False)
    out = []
    for n in items[:limit]:
        pkg = str(n.get("package", ""))
        app = pkg.split(".")[-1] if pkg else "غير معروف"
        title = str(n.get("title", "")).strip()[:40]
        text = str(n.get("text", "")).strip()[:40]
        if is_protected(pkg):
            out.append("إشعار من {} (تطبيق محروس — أُخفي محتواه)".format(app))
        else:
            piece = "من {}: {}".format(app, title)
            if text and text != title:
                piece += " — " + text
            out.append(piece)
    extra = "" if len(items) <= limit else "، و{} إشعارات أخرى".format(len(items) - limit)
    return "آخر الإشعارات: " + "؛ ".join(out) + extra


# ---------------- التنفيذ عبر Termux ----------------

def battery_text():
    out = _run(["termux-battery-status"])
    if not out:
        return "تعذر قراءة البطارية (ثبّت termux-api)."
    try:
        return format_battery(json.loads(out)) or "تعذر تحليل البطارية."
    except Exception:
        return "تعذر تحليل البطارية."


def wifi_text():
    out = _run(["termux-wifi-connectioninfo"])
    if not out:
        return "تعذر قراءة الشبكة (ثبّت termux-api وفعّل الواي فاي)."
    try:
        return format_wifi(json.loads(out)) or "تعذر تحليل الشبكة."
    except Exception:
        return "تعذر تحليل الشبكة."


def time_text():
    return format_time()


def notify_self(text):
    """إشعار لنفسك بعنوان إيكو — يرجع جملة النتيجة"""
    if not text:
        return "ماذا أذكّرك به؟"
    out = _run(["termux-notification", "--title", "تذكير من إيكو", "--content", text], timeout=10)
    if out is None and not shutil.which("termux-notification"):
        return "تعذر الإشعار (ثبّت termux-api) — المطلوب: " + text
    return "ذكرتك: " + text


def open_url(url):
    """فتح رابط في المتصفح — يرجع جملة النتيجة"""
    if not url:
        return "أي رابط أفتح؟"
    out = _run(["termux-open-url", url], timeout=15)
    if out is None and not shutil.which("termux-open-url"):
        return "تعذر فتح الرابط (ثبّت termux-api)."
    return "فتحت الرابط: " + url


def read_sms(limit=5, confirm=None):
    """قراءة آخر الرسائل — إذن Termux:API للـ SMS مطلوب + تأكيد إلزامي"""
    if confirm is None:
        confirm = lambda q: False      # بلا تأكيد = لا قراءة أبداً (أأمن افتراضاً)
    if not confirm("قراءة رسائلك الخاصة — أوافق؟"):
        return "لم أقرأ الرسائل بلا موافقتك."
    out = _run(["termux-sms-list", "-l", str(limit)], timeout=15)
    if not out:
        return "تعذر قراءة الرسائل (امنح Termux:API إذن SMS ثم أعد)."
    try:
        items = json.loads(out)
        return sms_summary(items, limit=3)
    except Exception:
        return "تعذر تحليل الرسائل."


def looks_like_url(value):
    """هل هذه القيمة رابط وليست اسم تطبيق؟ — دالة نقية"""
    v = (value or "").strip()
    if v.lower().startswith(("http://", "https://", "www.")):
        return True
    return bool(re.match(r"^\S+\.(com|net|org|io|sa|eg|me|tv|co)\S*$", v.lower()))


def is_helper(task):
    """هل الأمر كله أداة مساعدة محلية (لا يحتاج تطبيق أندرويد)؟"""
    try:
        intents = planner.parse_steps(task)
    except Exception:
        return False
    helper_intents = {"battery", "time_now", "wifi", "notify_self", "read_sms"}
    return bool(intents) and all(s.get("intent") in helper_intents for s in intents)


def handle(task, confirm=None):
    """
    تنفيذ أداة مساعدة واحدة وترجع جملتها المنطوقة —
    (البطارية/الوقت/الشبكة/التذكير/الرسائل). الأوامر المركبة «ثم» تُقسم مسبقاً.
    """
    try:
        intents = planner.parse_steps(task)
    except Exception:
        return "لم أفهم الأمر."
    for s in intents:
        intent = s.get("intent")
        if intent == "battery":
            return battery_text()
        if intent == "time_now":
            return time_text()
        if intent == "wifi":
            return wifi_text()
        if intent == "notify_self":
            return notify_self(s.get("value", ""))
        if intent == "read_sms":
            return read_sms(limit=5, confirm=confirm)
        if intent == "open" and looks_like_url(s.get("value", "")):
            return open_url(s.get("value", ""))
    return None


def notifications_text(limit=10, is_protected=None):
    """M7E — قراءة آخر الإشعارات عبر قارئ إشعارات التطبيق (GET /notifications)"""
    import phone
    try:
        res = phone.notifications(limit=limit)
    except Exception:
        return "تعذر قراءة الإشعارات."
    if not res.get("ok"):
        return str(res.get("error", "قارئ الإشعارات غير مفعّل."))
    items = res.get("notifications", []) or []
    return notifications_summary(items, limit=5, is_protected=is_protected)
