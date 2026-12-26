# -*- coding: utf-8 -*-
"""
v2 القسم 10.1/10.3 — سجل الأدوات:
- get_tools(): كل الأدوات المسجلة (واجهة Tool الموحدة).
- match_command(text): تحويل أمر عربي مباشر إلى أداة + معاملات (المستوى 0/1).
- tools_prompt(): قائمة الأدوات المختصرة (< 500 token) تُضاف إلى prompt
  النموذج المحلي ليختار الأداة المناسبة (10.3).

كل الأدوات تمر عبر run_tool (سلوك + موافقة + سجلات).
"""
import re

from tools import device_tools, alarm_tools, media_tools, files_tools, \
    settings_tools, notifications_tools

_TOOLS = []


def _register_all():
    global _TOOLS
    if _TOOLS:
        return _TOOLS
    for mod in (device_tools, alarm_tools, media_tools, files_tools,
                settings_tools, notifications_tools):
        mod.register(_TOOLS)
    return _TOOLS


def get_tools():
    """كل الأدوات المتاحة (تُنشأ مرة واحدة)"""
    return _register_all()


def get_tool(name):
    for t in get_tools():
        if t.name == name:
            return t
    return None


# ---------------- تحويل الأمر إلى أداة (المستوى 0/1) ----------------

_AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def _num(text):
    try:
        return int(str(text).translate(_AR_DIGITS).strip())
    except (TypeError, ValueError):
        return None


def _extract_minutes(text):
    m = re.search(r"(\d+)\s*(?:دقيق|دقيقة|دقايق|min)", str(text).translate(_AR_DIGITS))
    if m:
        return int(m.group(1)) * 60
    m = re.search(r"(\d+)\s*(?:ساع|ساعة|ساعات|hour)", str(text).translate(_AR_DIGITS))
    if m:
        return int(m.group(1)) * 3600
    m = re.search(r"(\d+)\s*(?:ثاني|ثانية|ثواني|sec)", str(text).translate(_AR_DIGITS))
    if m:
        return int(m.group(1))
    return None


_PATTERNS = [
    # الكشاف
    ("toggle_torch", r"(?:شغّل|شغل|افتح|روح)\s+(?:الكشاف|المصباح|اللمبة|torch|flashlight)"
                      r"|(?:اطفي|أطفي|اطف|اطفي|طفي|أطف|aطف)\s+(?:الكشاف|المصباح)",
     lambda m, t: {"state": "off" if re.search(r"اطف|أطف|طفي|اطفي", t) else "on"}),
    # المنبه
    ("set_alarm", r"(?:نبهني|نبّهني|ذكرني|ضبط|اضبط)\s+(?:الساعة|منبه|صباح|بالمنبه)?"
                  r"|منبه\s+الساعة",
     lambda m, t: {"hour": _num(re.search(r"(?:الساعة|المنبه)\s*(\d{1,2})", t.translate(_AR_DIGITS)).group(1)) if
                   re.search(r"(?:الساعة|المنبه)\s*(\d{1,2})", t.translate(_AR_DIGITS)) else _num(
                       re.search(r"(\d{1,2})(?::(\d{2}))?(?:\s*(?:صباحا|مساء))?", t.translate(_AR_DIGITS)).group(1)),
                  "minute": _num(re.search(r"(\d{1,2}):(\d{2})", t.translate(_AR_DIGITS)).group(2)) if
                   re.search(r"(\d{1,2}):(\d{2})", t.translate(_AR_DIGITS)) else 0}),
    # المؤقت
    ("set_timer", r"(?:ذكرني|ذكرني بعد|مؤقت|عداد)\s+(?:بعد)?|بعد\s+(\d+)",
     lambda m, t: {"seconds": _extract_minutes(t) or 60}),
    # الحافظة
    ("get_clipboard", r"(?:شنو|شو|وش|ايش|ماذا)\s+(?:في|عند)\s+(?:الحافظة|الحافظه|الكلبورد|clipboard)"
                      r"|(?:اقرا|اقرأ)\s+(?:الحافظة|الحافظه)",
     lambda m, t: {}),
    ("set_clipboard", r"(?:انسخ|نقل|احفظ|خزن)\s+(?:النص\s+)?(.+)\s+(?:في|الى|إلى)\s+(?:الحافظة|الحافظه)"
                       r"|(?:اكتب|حط|خزن)\s+(.+)\s+(?:في|بالحافظة)",
     lambda m, t: {"text": (m.group(1) or "").strip()}),
    # الوسائط
    ("media_control", r"(?:شغّل|شغل|شغلي)\s+(?:الموسيقى|الاغاني|الأغاني|الصوت|المشغل|الميديا|الموسيق)"
                      r"|(?:أيقف|ايقف|أوقف|وقف|اسكت|توقف)\s+(?:الموسيقى|الاغاني|الأغاني|الصوت|المشغل)"
                      r"|(?:التالي|اللي بعده|next|سكيب)"
                      r"|(?:السابق|اللي قبل|previous|رجّع)",
     lambda m, t: {"op": ("next" if re.search(r"التالي|بعده|next|سكيب", t) else
                          "previous" if re.search(r"السابق|قبل|previous|رجّع", t) else
                          "pause" if re.search(r"أيقف|ايقف|أوقف|وقف|اسكت|توقف", t) else "play")}),
    # الموقع
    ("get_location", r"(?:وين|ويني|موقعي|مكاني|وين انا|وين أنا|location| GPS)"
                      r"|(?:شنو|شو|وش)\s+موقعي",
     lambda m, t: {}),
    # الإشعارات (القراءة موجودة في helpers — الأداة للاستخدام البرمجي)
    ("get_notifications", r"(?:شنو|شو|وش|ايش)\s+(?:الإشعارات|الاشعارات|الجديدة)\s*(?:الجديدة|الجديد)?",
     lambda m, t: {"limit": 10}),
    # الإعدادات
    ("toggle_wifi", r"(?:افتح|شغل|روح)\s+(?:الواي فاي|الواي|الشبكة|wifi)"
                    r"|(?:اقفل|اطفي|اطف)\s+(?:الواي فاي|الواي|wifi)",
     lambda m, t: {}),
    ("toggle_bluetooth", r"(?:افتح|شغل|روح)\s+(?:البلوتوث|بلوتوث|bluetooth)"
                         r"|(?:اقفل|اطفي|اطف)\s+(?:البلوتوث|بلوتوث|bluetooth)",
     lambda m, t: {}),
    # الملفات
    ("search_files", r"(?:دور|ابحث|ابحث عن|لاقي|لق)\s+(?:لي\s+|على\s+|عن\s+)?(?:ملف\s+)?(.+)"
                     r"|(?:وين|شنو|شو)\s+(?:ملف|الملف)\s+(.+)",
     lambda m, t: {"pattern": (m.group(1) or "").strip()}),
]


def match_command(text):
    """
    مطابقة أمر نصي على أدوات مباشرة (المستوى 0/1 — بلا نموذج).
    يرجع (tool, args) أو (None, None).
    """
    t = str(text or "").strip()
    if not t:
        return None, None
    for name, pattern, argfn in _PATTERNS:
        try:
            m = re.search(pattern, t)
        except re.error:
            continue
        if m:
            tool = get_tool(name)
            if tool:
                try:
                    args = argfn(m, t)
                except Exception:
                    args = {}
                if args is not None:
                    return tool, args
    return None, None


# ---------------- كشف الأدوات للنموذج المحلي (10.3) ----------------

def tools_prompt(max_chars=1600):
    """
    قائمة الأدوات المختصرة لـ system prompt للنموذج المحلي (< 500 token):
    name + وصف + معاملات في سطر واحد لكل أداة.
    """
    lines = ["أدوات الجهاز المتاحة (استدعها بأمر مباشر، لا تبتكر غيرها):"]
    for t in get_tools():
        params = ", ".join("{}: {}".format(k, v) for k, v in
                           (t.parameters_schema or {}).items())
        line = "- {} — {}".format(t.name, t.description)
        if params:
            line += " [{}]".format(params)
        lines.append(line)
    out = "\n".join(lines)
    return out[:max_chars]


def tool_specs():
    """مواصفات الأدوات كاملة (JSON قابل للتسجيل)"""
    return [t.spec() for t in get_tools()]
