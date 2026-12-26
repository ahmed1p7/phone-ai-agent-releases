# -*- coding: utf-8 -*-
"""
الطبقة (ب): شجرة العناصر + بحث نصي — فهم فوري للأمر العربي بلا نموذج (50-200ms).

يحلل الأمر بقواعد بسيطة ويحوّله إلى خطوات قابلة للتنفيذ:
  «افتح إنستغرام»                → open_app (مطابقة fuzzy على قائمة التطبيقات)
  «اضغط تسجيل الدخول»            → find_and_click (بحث نصي في شجرة العناصر)
  «اكتب كيف حالك»                 → type
  «مرر لأسفل» / «ارجع» / «الرئيسية» → scroll / back / home
  «افتح الإعدادات ثم اضغط البلوتوث» → خطوتان بالترتيب
إن عجزت القواعد عن فهم الأمر كله → ترجع None فينتقل إيكو للطبقة التالية.
"""
import re

from matcher import normalize
from matcher.fuzzy import similarity

# M6 — سقف المهام الفرعية في أمر مركب واحد
MAX_SUBTASKS = 8

# M6 — الإجراءات المعروفة ووسائطها المطلوبة (للتحقق من الخطة قبل التنفيذ)
REQUIRED_ARGS = {
    "open_app": ("app",),
    "find_and_click": ("text",),
    "type": ("text",),
    "tap": ("x", "y"),
    "swipe": ("x1", "y1", "x2", "y2"),
    "scroll": (), "back": (), "home": (), "screenshot": (), "wait": (),
    "long_click": ("x", "y"), "click_node": ("id",),
    # الميزة 2/6 — زر الإرسال في نهاية الأوامر المركبة (بحث متعدد اللغات)
    "wa_press_send": (),
    # الميزة 2 — روابط عميقة مخزّنة من الذاكرة (الطبقة أ) عندما تُعاد
    "call": ("number",), "sms": ("number",), "share_text": ("text",),
    "open_url": ("url",),
}

# أفعال الأمر → نوايا (M5 — خريطة أفعال ثنائية اللغة: عربي + إنجليزي + أوامر مزيج)
_INTENTS = [
    # الجزء 4 — مهارة واتساب (قبل عامة الفتح حتى لا تختطف «افتح محادثة خالد»)
    ("send_whatsapp", r"(?:ابعت|ابعتل|ابعث|ارسل|أرسل|رسل|send|text)\s+.*(?:واتس|واتساب|whatsapp|wa\b)"
                      r"|(?:واتس|واتساب|whatsapp)\s*:?\s*(?:ابعت|ابعث|ارسل|send|text)"),
    ("open_whatsapp_chat", r"(?:افتح|افتحي|open)\s+(?:محادثة|محادثه|شات|chat)\s+(?:مع|with|ال)?\s*(.+)"
                           r"|(?:افتح|open)\s+(?:واتساب|واتس|whatsapp)\s+(?:محادثة|محادثه|chat|شات)\s+(?:مع\s+)?(.+)"),
    ("read_whatsapp", r"(?:اقرا|اقرأ|اقري|read)\s+(?:لي\s+)?(?:آخر|اخر|last|أحدث)?\s*"
                      r"(?:رسالة|رساله|رسائل|message|messages)\s*(?:من|من عند|from)\s*(.+)"
                      r"|(?:اقرا|اقرأ|read)\s+(?:ال)?(?:محادثة|المحادثة|chat|الشات)"),
    # الميزة 2 — كشف الروابط العميقة (التنفيذ في deep_links.py من eiko.py):
    # «اتصل على X» / «كلم X» / «أرسل رسالة لـ X: Y» / «شارك X»
    ("call",      r"^(?:اتصل|اتصال|كلم|call|dial)\s+(?:على\s+|بـ\s*|ب\s+|الى\s+|إلى\s+|مع\s+|رقم\s+)?(?!.+واتس)(.+)$"),
    ("sms_send",  r"^(?:أرسل|ارسل|ابعت|ابعث|send)\s+(?:رسالة|رساله|رسائل|sms|message)\s*(?:لـ|ل|الى|إلى|to)?\s*(.*)$"),
    ("share",     r"^(?:شارك|شاركي|شير|share)\s+(?:نص\s+|النص\s+)?(.+)$"),
    # الميزة 6 — «أرسل» وحدها في نهاية أمر مركب = اضغط زر الإرسال
    ("press_send", r"^(?:أرسل|ارسل|ابعت|ابعث|بعث|send|ارسله|أرسله)$"),
    ("open",     r"(?:افتح|فتح|شغل|شغّل|روح|روحي|launch|open|start)\s+(.+)"),
    ("click",    r"(?:اضغط|اضغطي|اضغطوا|انقر|كبس|دوس|باس|click|tap|press|hit)\s*(?:على\s+|في\s+|زر\s+|ب\s+|on\s+)?(.+)"),
    ("type",     r"(?:اكتب|اكتبي|اكتبوا|دوّن|دون|دوين|type|write|enter)\s+(.+)"),
    ("scroll",   r"(?:مرر|مرري|اسحب|اسحبي|اسكرول|سكرول|scroll|swipe)(?:\s+(لأسفل|للاسفل|للاسفل|تحت|لأعلى|للاعلى|للاعلى|فوق|لليمين|يمين|لليسار|يسار|down|up|left|right))?"),
    ("back",     r"(?:ارجع|ارجعي|رجوع|رجع|بروك|تراجع|back|go\s+back)"),
    ("home",     r"(?:الرئيسية|الرئيسيه|الشاشة الرئيسية|home screen|home|ديباق)"),
    ("screenshot", r"(?:التقط صورة|التقط|لقطة|صورة|سكرينشوت|capture screen|take a screenshot|screenshot)"),
    # M7C — قراءة الشاشة صوتاً من شجرة العناصر
    ("read_screen", r"(?:اقرا الشاشه|اقرا الشاشة|اقرأ الشاشة|اقرا لي الشاشه|اقرأ لي الشاشة|قرا الشاشه|وش مكتوب|شو مكتوب|read the screen|read screen|read this)"),
    # الميزة 4 — «شنو على الشاشة؟» / «وين أنا؟» — سياق كامل بلا نموذج
    ("screen_context", r"(?:شنو|شو|وش|ايش|ماذا|خبرني)\s+(?:على|في)\s+(?:الشاشة|الشاشه)"
                       r"|وين\s+أنا|وين\s+انا|أين\s+أنا|شنو\s+التطبيق|شو\s+التطبيق|وش\s+التطبيق"
                       r"|what(?:'s|\s+is)\s+on\s+(?:the\s+)?screen"),
    # M7D — الأدوات المساعدة المحلية (Termux:API)
    ("battery",    r"(?:كم|وش|شو|كيف|حالة)\s*(?:البطاريه|البطارية|الشحن|الباتري)|battery(?: status)?"),
    ("time_now",   r"(?:كم الوقت|كم الساعه|كم الساعة|وش الوقت|شو الساعه|شو الساعة|وقت|الوقت|what time|time now)"),
    ("wifi",       r"(?:وش|شو|كيف)\s*(?:الواي فاي|الواي|الشبكه|الشبكة)|wifi(?: status)?|حالة الشبكة"),
    ("notify_self", r"(?:ذكرني|افتكرلي|ذكرني ب)\s*(?:بـ\s+|ان\s+|ب\s*)?(.+)"),
    ("read_sms",   r"(?:اقرا|اقرأ)\s*(?:لي\s+)?(?:الرسايل|الرسائل|الرساله|الرسالة|رسائلي)|read(?: my)? (?:sms|messages|texts)"),
    # M7E — قراءة الإشعارات من قارئ إشعارات التطبيق
    ("read_notifications", r"(?:اقرا|اقرأ)\s*(?:لي\s+)?(?:الاشعارات|الإشعارات|اشعاراتي|إشعاراتي)|read(?: my)? notifications|notifications please"),
]


def summarize_screen(screen, max_items=12):
    """
    M7C — ملخص منطوق من شجرة العناصر (دالة نقية):
    أبرز النصوص الظاهرة + اسم التطبيق، وتنبيه عند وجود WebView/Canvas
    (محتوى مرئي تقرؤه الطبقات البصرية أدق)، وتلخيص عند كثرة العناصر.
    """
    if not (screen or {}).get("ok"):
        return "تعذر قراءة الشاشة الآن."
    texts = []
    visual = False
    for node in screen.get("ui_tree", []) or screen.get("nodes", []):
        t = str(node.get("text") or node.get("desc") or "").strip()
        if t and t not in texts:
            texts.append(t)
        cls = str(node.get("cls", "")).lower()
        if "webview" in cls or "canvas" in cls:
            visual = True
    app = screen.get("active_package") or screen.get("app") or ""
    head = "أقرأ الشاشة" + (" في {}:".format(app) if app else ": ")
    if not texts:
        base = "لا نصوص مقروءة على الشاشة — ربما صورة أو لعبة تحتاج الرؤية."
    else:
        items = "، و".join(texts[:max_items])
        extra = "" if len(texts) <= max_items else "، و{} عناصر أخرى".format(
            len(texts) - max_items)
        base = items + extra
    if visual:
        base += " (يوجد محتوى ويب/رسم — الرؤية تقرؤه أدق)"
    return head + base


def validate_plan(steps):
    """
    M6 — التحقق من الخطة (JSON مهيكل) قبل التنفيذ:
    كل إجراء معروف ووسائطه المطلوبة موجودة والعدد داخل السقف.
    يرجع (صالحة؟, قائمة الأخطاء) — بلا هاتف.
    """
    errors = []
    if not steps:
        errors.append("خطة فارغة")
        return False, errors
    if len(steps) > MAX_SUBTASKS:
        errors.append("أكثر من {} مهمة فرعية في أمر واحد".format(MAX_SUBTASKS))
    for i, s in enumerate(steps):
        action = s.get("action")
        if action not in REQUIRED_ARGS:
            errors.append("خطوة {}: إجراء غير معروف: {}".format(i + 1, action))
            continue
        args = s.get("args") or {}
        for req in REQUIRED_ARGS[action]:
            if not args.get(req):
                errors.append("خطوة {}: {} يحتاج {}".format(i + 1, action, req))
    return (not errors), errors


def clarify(task):
    """
    M6 — سؤال توضيحي عند نقص المعطيات في أمر حساس:
    «أرسل رسالة» بلا مستلم → «إلى من؟» / «اتصل» بلا رقم أو اسم → «بمن؟»
    يرجع السؤال أو None إن كان الأمر مكتملاً. دالة نقية.
    """
    n = normalize(task or "")
    # رسالة بلا مستلم: نبحث عن «إلى/الى/ل/لـ/to + طرف» بعد التطبيع (إلى→الي،
    # لـ→ل بعد حذف التطويل، واللم بداية كلمة حتى لا تطابق لام نهاية «أرسل»)
    if re.search(r"(?:ارسل|ابعث|ابعت|ارسال|send|message)", n):
        if not re.search(r"(?:الي\s+\S+|(?<!\S)ل\s+\S+|\bto\s+\S+)", n):
            return "إلى من أرسل الرسالة؟"
    # مكالمة بلا طرف: نبحث عن أي معطى بعد الفعل (اسم/رقم/بـX/إلى X/to X)
    if re.search(r"(?:اتصل|كلم|call|dial)", n):
        if not re.search(r"(?:اتصل|كلم|call|dial)\s+\S+", n):
            return "بمن أتصل؟"
    return None


def _clean_value(value):
    """تنظيف القيمة من ألف التعريف وحروف الجر الزائدة وأوامر الوصل"""
    v = value.strip(" ،,.؟?«»\"'")
    v = re.sub(r"^(?:ال|و|ثم|وفي|في|على|من|الى|إلى)\s+", "", v).strip()
    return v


def _split_steps(task):
    """
    الميزة 6 — تقسيم الأمر المركب: «ثم» / «بعدين» / «وبعدها» / «وبعد» (عربي/إنجليزي)
    دائماً، و«و» فقط قبل فعل أمر معروف.
    """
    parts = re.split(r"\s+(?:ثم|بعدين|وبعدها|وبعد|then|and\s+then)\s+", task, flags=re.IGNORECASE)
    if len(parts) > 1:
        return [p.strip() for p in parts if p.strip()]
    # «و» الوصل: نقسم فقط إذا تلاها فعل أمر معروف
    verbs = "افتح|فتح|شغل|شغّل|اضغط|اضغطي|انقر|اكتب|اكتبها|اكتبوا|مرر|مرري|اسحب|اسحبي|ارجع|رجوع|التقط|روح|روحي"
    split = re.split(r"\s+و(?:\s+(?:{}))\s+".format(verbs), task)
    return [p.strip() for p in split if p.strip()]


def parse_steps(task):
    """
    تحليل نص الأمر إلى قائمة نوايا (عربي/إنجليزي/مزيج — M5):
    [{"intent": "open", "value": "انستغرام"}, {"intent": "click", "value": "البلوتوث"}, ...]
    يرجع قائمة فارغة إن لم يفهم شيئاً.
    """
    steps = []
    for chunk in _split_steps(task):
        matched = False
        for intent, pattern in _INTENTS:
            m = re.search(pattern, chunk, re.IGNORECASE)
            if m:
                g = m.group(1) if m.groups() else None
                value = (g or "").strip()
                steps.append({"intent": intent, "value": _clean_value(value) if value else ""})
                matched = True
                break
        if not matched:
            return []  # جزء غير مفهوم → الطبقة كلها تعجز، لا نفهم نصف الأمر
    return steps


def _match_app(value, apps):
    """
    مطابقة اسم تطبيق (عربي/إنجليزي) على قائمة التطبيقات من الهاتف.
    يرجع اسم الحزمة أو None.
    """
    if not value:
        return None
    nvalue = normalize(value)
    best_pkg, best_score = None, 0.0
    for app in apps:
        label = app.get("app", "")
        pkg = app.get("package", "")
        score = max(similarity(value, label), similarity(nvalue, pkg))
        if score > best_score:
            best_score = score
            best_pkg = pkg
    # 0.45 عتبة متسامحة: «انستغرام» يقارب «Instagram» بحروف مختلفة
    return best_pkg if best_score >= 0.45 else None


def _scroll_direction(value):
    """تحويل كلمة الاتجاه إلى direction المطلوبة"""
    v = normalize(value or "")
    if any(w in v for w in ("اسفل", "تحت", "دون", "منزل")):
        return "down"
    if any(w in v for w in ("اعلى", "فوق", "لأعلى", "علية")):
        return "up"
    if "يمين" in v:
        return "right"
    if "يسار" in v:
        return "left"
    return "down"  # افتراضي: لأسفل


def plan(task, screen, apps, hints=None):
    """
    تحويل الأمر إلى خطوات تنفيذية جاهزة للـ executor.
    screen: شجرة العناصر الحالية (نستخدمها للتحقق من وجود النصوص)
    apps: قائمة التطبيقات [{"app","package"}]
    hints: الميزة 7 — تلميحات انعكاس من فشل سابق (تُعرض فقط في التشخيص —
    لا تغير الخطة، لكن تساعد في قراءة سبب فشل مشابه عند التتبع).
    يرجع قائمة خطوات [{"action","args",...}] أو None إن عجزت القواعد.

    ملاحظة قاعدة السرعة رقم 1: لا نطلب أي لقطة شاشة هنا — الشجرة تكفي.
    """
    intents = parse_steps(task)
    if not intents:
        return None

    # نصوص العناصر المتاحة الآن — للتحقق قبل التخطيط للنقر
    available_texts = set()
    for node in (screen or {}).get("ui_tree", []) or (screen or {}).get("nodes", []):
        for key in ("text", "desc"):
            t = node.get(key)
            if t:
                available_texts.add(normalize(t))

    steps = []
    for it in intents:
        intent, value = it["intent"], it.get("value", "")
        if intent == "open":
            pkg = _match_app(value, apps or [])
            if not pkg:
                return None  # لم نجد التطبيق → دع الطبقات الأعلى تحاول
            steps.append({"action": "open_app", "args": {"app": pkg}, "wait_after": 1200})
        elif intent == "click":
            if not value:
                return None
            # لو النص ظاهر الآن مباشرة أو سيظهر لاحقاً بعد خطوة سابقة — اقبل
            steps.append({"action": "find_and_click", "args": {"text": value},
                          "wait_after": 500, "expect_next": value})
        elif intent == "type":
            if not value:
                return None
            steps.append({"action": "type", "args": {"text": value}})
        elif intent == "scroll":
            steps.append({"action": "scroll", "args": {"direction": _scroll_direction(value)},
                          "wait_after": 400})
        elif intent == "back":
            steps.append({"action": "back", "args": {}})
        elif intent == "home":
            steps.append({"action": "home", "args": {}})
        elif intent == "screenshot":
            # فقط لأن المستخدم طلبها صراحة (قاعدة السرعة رقم 1)
            steps.append({"action": "screenshot", "args": {"mask": True}})
        elif intent == "press_send":
            # الميزة 6 — «أرسل» وحدها: زر الإرسال متعدد اللغات (بحث res/وصف/نص)
            steps.append({
                "action": "wa_press_send",
                "args": {"texts": ["أرسل", "ارسل", "إرسال", "Send", "send", "Send message"]},
                "wait_after": 800,
            })
        else:
            # نوايا الروابط العميقة (call/sms_send/share) ينفذها deep_links.py
            # من eiko.py قبل هذه الطبقة — إن وصلت هنا فالطبقة لا تفهمها
            return None

    # تحقق أولي: خطوة النقر الأولى يجب أن يكون نصها متاحاً الآن إن كانت أول خطوات المهمة
    if steps and steps[0]["action"] == "find_and_click":
        v = normalize(steps[0]["args"].get("text", ""))
        if v and available_texts:
            # نص متاح؟ رائع. ليس متاحاً؟ نتركه للطبقات الأعلى (قد يكون سيظهر بعد فتح تطبيق)
            pass
    return steps or None


# ================= v2 القسم 12.2 — ضغط السياق ثلاثي المستويات =================

def _truncate_tool_outputs(text, tail_chars=200):
    """(1) اقتطاع مخرجات الأدوات القديمة: آخر 200 حرف من كل نتيجة أداة قديمة."""
    if not text or len(text) <= tail_chars:
        return text
    return "…" + text[-int(tail_chars):]


def compress_context(history, max_tokens=1200, summarize_fn=None):
    """
    ضغط السياق قبل كل استدعاء للنموذج المحلي (12.2) — دالة نقية على النص:
    1) اقتطاع مخرجات الأدوات القديمة (آخر 200 حرف).
    2) نافذة منزلقة: آخر 5 تفاعلات كاملة فقط.
    3) تلخيص: إن بقي السياق أطول من max_tokens (كلمة≈حرف/2 عربي) نلخّص
       الأقدم بالنموذج المحلي إن أُعطي summarize_fn، وإلا نقتطع بشدة.
    """
    if not history:
        return ""
    lines = [str(x) for x in (history.split("\n") if isinstance(history, str)
                              else history)]
    # (1) و(2): قسّم لتفاعلات بالسطور الفارغة/الخطوات، أبقِ آخر 5
    interactions, current = [], []
    for line in lines:
        if line.strip() and not line.startswith("خطوة") and not line.startswith("تحذير"):
            current.append(line)
        else:
            if current:
                interactions.append("\n".join(current))
                current = []
            if line.strip():
                current = [line]
    if current:
        interactions.append("\n".join(current))
    kept = interactions[-5:]
    # اقتطاع كل تفاعلة قديمة (غير الأخيرة) إلى آخر 200 حرف
    if len(kept) > 1:
        kept = [_truncate_tool_outputs(x) for x in kept[:-1]] + [kept[-1]]
    out = "\n".join(kept)
    # (3) حد الرموز: تقدير عربي خشن (رمز ≈ 1.7 حرف)
    if len(out) > int(max_tokens) * 1.7:
        if summarize_fn is not None:
            try:
                summary = summarize_fn(out[:len(out) // 2])
                if summary:
                    out = str(summary)[:800] + "\n…\n" + kept[-1][-400:]
            except Exception:
                pass
        if len(out) > int(max_tokens) * 1.7:
            out = out[-int(int(max_tokens) * 1.7):]
    return out
