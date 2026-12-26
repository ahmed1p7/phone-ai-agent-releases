# -*- coding: utf-8 -*-
"""
مهارة واتساب في إيكو (الجزء 4) — إرسال وقراءة وفتح محادثات بصوت أو نص:

الأوامر المدعومة (عربي/إنجليزي/مزيج):
  «ابعت لأمي على واتساب: أنا بالطريق»
  «send WhatsApp to Ali: I'm late»
  «افتح محادثة خالد» / «open chat with Khaled»
  «اقرأ آخر رسالة من أمي» / «read last message from Ali»

قواعد الأمان الإلزامية (ليست اختيارية):
  1) كل إرسال يمر بتأكيد: نقرأ المستلم والنص حرفياً وننتظر نعم — لا إرسال بلا نعم.
  2) حدود إرسال (عدد/دقيقة وعدد/ساعة من config — افتراضيات منخفضة) ولا
     جماعي ولا بث ولا تكرار مجدول.
  3) لا رد آلي على رسائل أحد أبداً (لا يوجد مسار فيه أصلاً).
  4) بعد الإرسال نتحقق أن الرسالة ظهرت في الشجرة — والفشل يقال كما هو.
  5) سجل كل إرسال (المستلم + الوقت + النتيجة) بلا نص الرسالة أبداً.

إستراتيجية الإرسال (الأكثر موثوقية أولاً):
  أ) رابط wa.me الرسمي بالرقم مع النص المعياري (?text=) — يفتح المحادثة
     والرسالة مكتوبة جاهزة في حقل الإدخال — ثم نضغط زر الإرسال عبر
     إمكانية الوصول (متعدد اللغات: إرسال/Send/Invia...) ونتحقق بعدها.
  ب) البديل: فتح التطبيق ثم البحث في الشجرة عن اسم المستلم والنقر عليه
     ثم كتابة الرسالة ثم زر الإرسال.

المطابقة لا تعتمد على لغة واحدة ولا على معرّف هش: معرّف المورد (res)
أولاً ثم وصف المحتوى ثم النص — بعد كل خطوة نتحقق من الشجرة، ولو تغيّرت
واجهة واتساب في تحديث قادم نفشل بأمان برسالة واضحة ونعرض إعادة التعلم.

كل الدوال النقية (تحليل الأمر، مطابقة الأسماء، حدود الإرسال، بناء الروابط،
فحص زر الإرسال في الشجرة، تلخيص القراءة) تُختبر بلا هاتف — مع شجرة واجهة وهمية.
"""
import json
import os
import re
import time
import urllib.parse

from matcher import normalize
from matcher.fuzzy import similarity

# أسماء حزم واتساب (الرسمية فقط)
WA_PACKAGES = ("com.whatsapp.w4b", "com.whatsapp")
WA_PREFIX = "com.whatsapp"

# زر الإرسال — بعدد لغات (المعرّف أولاً ثم الوصف/النص)
SEND_BUTTON_RES = "send"
SEND_BUTTON_LABELS = (
    "إرسال", "ارسال",          # العربية
    "send",                    # الإنجليزية
    "invia",                   # الإيطالية
)

# مفاتيح الرفض في قراءة الرسائل صوتاً داخل التطبيقات المحروسة يديرها eiko.py


# ================= تحليل نص الأمر =================

# أفعال الإرسال + كلمة واتساب في نفس الأمر
_SEND_RE = re.compile(
    r"(?:ابعت|ابعتل|ابعث|ارسل|أرسل|رسل|وهب|send|text)\s+.*(?:واتس|whatsapp|wa\b)"
    r"|(?:واتس|واتساب|whatsapp)\s*:?\s*(?:ابعت|ابعث|ارسل|send)"
    r"|send\s+(?:a\s+)?whatsapp\s+(?:message\s+)?to\s+(.+)",
    re.IGNORECASE,
)
# فتح محادثة باسم
_OPEN_CHAT_RE = re.compile(
    r"(?:افتح|افتحي|فتح|open)\s+(?:محادثة|محادثه|شات|chat)\s+(?:مع|مع\s+|with\s+|ال)?\s*(.+)"
    r"|(?:افتح|open)\s+(?:واتساب|واتس|whatsapp)\s+(?:محادثة|محادثه|chat|شات)\s+(?:مع\s+)?(.+)",
    re.IGNORECASE,
)
# قراءة آخر رسالة من شخص
_READ_RE = re.compile(
    r"(?:اقرا|اقرأ|اقري|read)\s+(?:لي\s+)?(?:آخر|اخر|last|أحدث|احدث)?\s*"
    r"(?:رسالة|رساله|رسائل|message|messages|msgs?)\s*(?:من|من عند|from)\s*(.+)"
    r"|(?:اقرا|اقرأ|read)\s+(?:ال)?(?:محادثة|المحادثة|chat|الشات)",
    re.IGNORECASE,
)


def classify(task):
    """
    تصنيف الأمر إلى (النوع, البقية) — دالة نقية:
      send_whatsapp / open_whatsapp_chat / read_whatsapp / None
    البقية هي ما تبقى بعد كلمة الأمر (اسم المستلم + الرسالة أو اسم المحادثة).
    يُفحص الإرسال أولاً (أكثر خصوصية) ثم الفتح ثم القراءة.
    """
    t = (task or "").strip()
    if not t:
        return None, ""
    if _SEND_RE.search(t):
        return "send_whatsapp", t
    m = _OPEN_CHAT_RE.search(t)
    if m:
        rest = m.group(1) or m.group(2) or ""
        return "open_whatsapp_chat", rest.strip(" ،,:")
    m = _READ_RE.search(t)
    if m:
        rest = (m.group(1) if m.group(1) is not None else "") or ""
        return "read_whatsapp", rest.strip(" ،,:")
    return None, ""


def parse_send(task):
    """
    تفكيك أمر إرسال إلى (استعلام المستلم, نص الرسالة) — دالة نقية:
      «ابعت لأمي على واتساب: أنا بالطريق»   → («أمي», «أنا بالطريق»)
      «send WhatsApp to Ali: I'm late»       → («Ali», «I'm late»)
      «ابعت لأمي أنا بالطريق»                → («أمي», «أنا بالطريق»)
    الفاصل الأولوية للنقطتين «:» وإلا نستخرج الرسالة بعد اسم المستلم.
    """
    t = (task or "").strip()
    if not t:
        return None, None
    # ١) صيغة النقطتين: المستلم قبل «:» والرسالة بعدها — أدق صيغة
    #    (حارس البادئة: ل/في/على/to لا تطابق وسط كلمة مثل «سلعة»)
    m = re.search(r"\s*(?<![\w\u0600-\u06FF])(?:لـ|ل|الى|إلى|في|على|to|for)\s*(.+?)\s*(?:على|في)?\s*"
                  r"(?:واتساب|واتس|whatsapp)\s*:\s*(.+)$", t, re.IGNORECASE)
    if m:
        return _clean_contact(m.group(1)), m.group(2).strip(" «»\"'،")
    m = re.search(r"(?:واتساب|واتس|whatsapp)\s*(?:لـ|ل|الى|إلى|to)\s*([^:،]+?)\s*:\s*(.+)$",
                  t, re.IGNORECASE)
    if m:
        return _clean_contact(m.group(1)), m.group(2).strip(" «»\"'،")
    # ٢) الإنجليزية: send whatsapp to <X>: <msg> أو send to <X> <msg>
    m = re.search(r"send\s+(?:a\s+)?(?:whatsapp\s+)?(?:message\s+)?to\s+([\w\u0600-\u06FF .'-]+?)"
                  r"(?:\s*:\s*|\s+)(.+)$", t, re.IGNORECASE)
    if m and normalize(m.group(1)):
        return _clean_contact(m.group(1)), m.group(2).strip(" «»\"'،")
    # ٤) أمر بلا رسالة أصلاً: «ابعت لأمي على واتساب» — نعرف المستلم ونطلب الرسالة
    m = re.search(r"(?:ابعت|ابعتل|ابعث|ارسل|أرسل|رسل)\s*(?:رسالة\s+)?(?:لـ|ل|الى|إلى|في|على)?\s*"
                  r"([\u0600-\u06FF\w]+)\s*(?:على\s+|في\s+)?(?:ال)?(?:واتس(?:اب)?|whatsapp)\s*$",
                  t, re.IGNORECASE)
    if m:
        return _clean_contact(m.group(1)), None
    # ٣) العربية بلا نقطتين: «ابعت لأمي أنا بالطريق» — الرسالة بعد المستلم
    m = re.search(r"(?:ابعت|ابعتل|ابعث|ارسل|أرسل|رسل)\s*(?:رسالة\s+)?(?:لـ|ل|الى|إلى|في|على)?\s*"
                  r"([\u0600-\u06FF\w]+)\s*(?:على\s+(?:ال)?واتس(?:اب)?|في\s+(?:ال)?واتس(?:اب)?"
                  r"|whatsapp)?\s+(.+)$", t)
    if m:
        rest = m.group(2).strip()
        # إن كانت البقية مجرد «واتساب» فالرسالة مفقودة
        if normalize(rest) in ("واتساب", "واتس", "whatsapp", ""):
            return _clean_contact(m.group(1)), None
        return _clean_contact(m.group(1)), rest.strip(" «»\"'،")
    return None, None


def _clean_contact(value):
    """تنظيف استعلام المستلم من حروف الجر والفواصل الزائدة"""
    v = (value or "").strip(" ،,«»\"':")
    v = re.sub(r"^(?:رسالة|رساله|رساله ل|الرسالة)\s*", "", v).strip()
    v = re.sub(r"\s+(?:على|في|على|في)\s+(?:ال)?واتس(?:اب)?\s*$", "", v, flags=re.IGNORECASE)
    v = re.sub(r"\s+whatsapp\s*$", "", v, flags=re.IGNORECASE)
    return v.strip()


# ================= مطابقة المستلم =================

def digits_only(phone):
    """أرقام فقط (wa.me يريد الرقم الدولي بلا + أو مسافات أو شرطات) — دالة نقية"""
    return re.sub(r"\D", "", str(phone or ""))


def is_valid_number(phone):
    """رقم معقول: 7-15 خانة رقمية (E.164 بدون +)"""
    d = digits_only(phone)
    return 7 <= len(d) <= 15


def match_contact(query, contacts, min_score=0.55):
    """
    مطابقة اسم مستلم على قائمة جهات الاتصال (قاموسات name/number) — دالة نقية:
      تطابق تام بعد التطبيع العربي → احتواء → تشابه fuzzy.
    يرجع (الأفضل أو None, كل المرشحين القريبين):
      مرشح واحد واضح → (الأفضل, [الأفضل])
      أكثر من واحد متقارب → (None, [هم]) — السائل يسأل «أيهما تقصد؟»
      لا شيء → (None, [])
    """
    if not query:
        return None, []
    nq = normalize(str(query))
    if not nq:
        return None, []
    scored = []
    for c in contacts or []:
        name = str(c.get("name", ""))
        num = str(c.get("number", ""))
        nn = normalize(name)
        score = 0.0
        if nn == nq:
            score = 1.0
        elif nq in nn:
            score = 0.9
        elif num and digits_only(num).endswith(digits_only(nq)) and digits_only(nq):
            score = 0.85     # المستلم رقم أصلاً (من الأسماء البديلة)
        else:
            score = similarity(str(query), name)
        if score >= min_score - 0.12:
            scored.append((score, c))
    if not scored:
        return None, []
    scored.sort(key=lambda sc: -sc[0])
    best_score, best = scored[0]
    if best_score < min_score:
        return None, []
    # غموض: مرشح ثانٍ يقرّب الأفضل (فرق ≤ 0.05)
    close = [c for s, c in scored if s >= best_score - 0.05]
    if len(close) > 1:
        return None, close
    return best, [best]


def resolve_app(apps, preference=None):
    """
    أي واتساب نستخدم؟ — دالة نقية:
      واتساب بيزنس (com.whatsapp.w4b) والتطبيق العادي (com.whatsapp) —
      إن وجد الاثنان: تفضيل المستخدم من config (business|regular) أو None ليُسأل مرة.
    يرجع (الحزمة أو None, المتاحان, يجب_السؤال؟)
    """
    found = []
    for pkg in WA_PACKAGES:
        for a in apps or []:
            if str(a.get("package", "")) == pkg:
                found.append(pkg)
                break
    pref = {"business": "com.whatsapp.w4b", "regular": "com.whatsapp",
            "w4b": "com.whatsapp.w4b", "wa": "com.whatsapp"}.get(
                str(preference or "").strip().lower())
    if pref and pref in found:
        return pref, found, False
    if not found:
        return None, found, False
    if len(found) == 1:
        return found[0], found, False
    # كلاهما — التفضيل الفارغ أو غير معروف يعني السؤال مرة
    return (pref if pref in found else None), found, pref is None


# ================= حدود الإرسال =================

class RateLimiter(object):
    """
    حدود إرسال منزلقة — دالة نقية قابلة للاختبار:
      max_per_minute و max_per_hour من config (افتراضيات منخفضة).
      allow(now) → True ويُسجَّل الإرسال، أو False (منع) بلا تسجيل.
    """

    def __init__(self, max_per_minute=3, max_per_hour=10):
        self.max_per_minute = max(1, int(max_per_minute))
        self.max_per_hour = max(1, int(max_per_hour))
        self._minute = []
        self._hour = []

    def allow(self, now=None):
        now = float(now if now is not None else time.time())
        self._minute = [t for t in self._minute if now - t < 60.0]
        self._hour = [t for t in self._hour if now - t < 3600.0]
        if len(self._minute) >= self.max_per_minute:
            return False
        if len(self._hour) >= self.max_per_hour:
            return False
        self._minute.append(now)
        self._hour.append(now)
        return True

    def remaining(self, now=None):
        now = float(now if now is not None else time.time())
        self._minute = [t for t in self._minute if now - t < 60.0]
        self._hour = [t for t in self._hour if now - t < 3600.0]
        return min(self.max_per_minute - len(self._minute),
                   self.max_per_hour - len(self._hour))


# ================= الروابط والنصوص =================

def build_wa_me_url(phone, text=None):
    """
    رابط wa.me الرسمي: https://wa.me/<رقم دولي>?text=<نص معياري> — دالة نقية.
    الرقم أرقام فقط بلا + أو مسافات. النص يُرمّز percent-encoding.
    """
    d = digits_only(phone)
    if not (7 <= len(d) <= 15):
        return None
    url = "https://wa.me/" + d
    if text:
        url += "?text=" + urllib.parse.quote(str(text), safe="")
    return url


def confirmation_text(recipient_label, message):
    """
    نص التأكيد — نقرأ المستلم والرسالة حرفياً ثم ننتظر نعم/لا — دالة نقية.
    (الإرسال بلا نعم صريح ممنوع — قاعدة الجزء 4 رقم 1)
    """
    return "سأرسل إلى «{}» الرسالة: «{}» — أرسل؟ قل نعم أو لا.".format(
        recipient_label, message)


def send_button_candidates(tree):
    """
    فحص شجرة الواجهة الوهمية للعثور على زر الإرسال — دالة نقية تُختبر:
    الأولوية: معرّف المورد (res يحتوي send) ثم وصف المحتوى ثم النص
    (بعد التطبيع العربي وبلا حساسية حالة) — يرجع العنصر أو None.
    """
    best = None
    best_rank = 99
    for node in tree or []:
        res = str(node.get("res") or "")
        desc = str(node.get("desc") or "")
        text = str(node.get("text") or "")
        rank = None
        if res and SEND_BUTTON_RES in res.lower():
            rank = 0
        elif desc and any(normalize(l) == normalize(desc) for l in SEND_BUTTON_LABELS):
            rank = 1
        elif text and len(text) <= 20 and any(
                normalize(l) == normalize(text) for l in SEND_BUTTON_LABELS):
            rank = 2
        if rank is not None and (best is None or rank < best_rank or
                                 (rank == best_rank and node.get("clickable"))):
            best = node
            best_rank = rank
    return best


def summarize_read(messages, contact_label=None, is_protected=None):
    """
    ملخص منطوق لقراءة المحادثة — دالة نقية:
      أقصر 3 رسائل (الأحدث أولاً) باسم المستلم، وبلا أرقام كاملة.
      داخل تطبيق محروس → رفض القراءة صوتاً (قاعدة السرعة رقم 3).
    """
    if is_protected is not None and is_protected:
        return "المحادثة داخل تطبيق محروس — لا أقرأها صوتاً بلا تأكيدك."
    msgs = [str(m).strip() for m in (messages or []) if str(m).strip()]
    if not msgs:
        return "لا رسائل مقروءة في المحادثة المفتوحة."
    head = "آخر رسائل {}".format(contact_label) if contact_label else "آخر الرسائل"
    body = "؛ ".join(m[:80] for m in msgs[:3])
    return "{}: {}".format(head, body)


def message_from_notifications(items, contact_query=None, is_protected=None):
    """
    آخر رسالة واتساب من قارئ الإشعارات — دالة نقية:
      فلترة حزم واتساب (+ البحث باسم إذا طُلب) — نص الرسالة مختصر.
    """
    out = []
    for n in items or []:
        pkg = str(n.get("package", ""))
        if not pkg.startswith(WA_PREFIX):
            continue
        title = str(n.get("title", "")).strip()
        if contact_query and contact_query.strip():
            nq = normalize(contact_query)
            if nq and nq not in normalize(title):
                continue
        out.append({"from": title, "text": str(n.get("text", "")).strip()[:80]})
    return out


# ================= السجل =================

def log_send(path, recipient_label, ok, package, detail=""):
    """
    سجل الإرسال — دالة نقية: المستلم + الوقت + النتيجة فقط،
    **بلا نص الرسالة أبداً** (قاعدة الجزء 4 رقم 5). سطر JSON في ملف بيانات إيكو.
    """
    entry = {
        "ts": time.time(),
        "recipient": str(recipient_label)[:60],
        "ok": bool(ok),
        "package": str(package)[:40],
    }
    if detail:
        entry["detail"] = str(detail)[:120]
    try:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return True
    except Exception:
        return False


# ================= التنفيذ (يحتاج الهاتف) =================

def wa_config():
    """إعدادات واتساب من config مع الافتراضيات الآمنة"""
    try:
        from security import CONFIG
        cfg = CONFIG.get("whatsapp")
        if isinstance(cfg, dict):
            return cfg
    except Exception:
        pass
    return {}


def _rate_limiter():
    """
    مقيّد الإرسال — مفرد يعيش طوال عمر العملية (حد الدقيقة/الساعة حقيقي عبر
    الأوامر، لا مقيّد جديد في كل أمر يعطل الحد). إعادة الضبط بـ reset_rate_limiter().
    """
    global _RATE_LIMITER
    cfg = wa_config()
    if _RATE_LIMITER is None:
        _RATE_LIMITER = RateLimiter(
            cfg.get("max_per_minute", 3),
            cfg.get("max_per_hour", 10),
        )
    return _RATE_LIMITER


_RATE_LIMITER = None


def reset_rate_limiter():
    """إعادة ضبط مقيّد الإرسال (للاختبارات أو بعد تغيير config)"""
    global _RATE_LIMITER
    _RATE_LIMITER = None


# تقسيم الأمر المركب («افتح واتساب ثم ابعت لعلي: متأخر») — نفس قاعدة planner
_COMPOUND_RE = re.compile(r"\s+(?:ثم|بعدين|then|and\s+then)\s+", re.IGNORECASE)


def split_chunks(task):
    """أجزاء أمر مركب — دالة نقية (تصنيف كل جزء على حدة)"""
    parts = [p.strip() for p in _COMPOUND_RE.split(task or "") if p.strip()]
    return parts or [(task or "").strip()]


def handle(task, phone, confirm_fn, is_protected_fn=None, verbose=False, log_path=None):
    """
    نقطة الدخول للوكيل — تنفيذ أمر واتساب كامل أو None إن لم يكن أمر واتساب.
    يرجع قاموس نتيجة بنفس شكل run_task: {success, summary, layer}.
    الأوامر المركبة: يصنَّف كل جزء («ثم») على حدة — الجزء الواتسابي يُنفذ كاملاً.
    كل إرسال: حدود → مطابقة مستلم (سؤال عند الغموض) → تأكيد بقراءة النص →
    رابط wa.me → ضغط زر الإرسال → تحقق → سجل بلا محتوى.
    """
    kind, rest = classify(task)
    executed_task = task
    if kind is None:
        # أمر مركب: نبحث عن جزء واتسابي في الأجزاء
        for chunk in split_chunks(task):
            k, r = classify(chunk)
            if k is not None:
                kind, rest = k, r
                executed_task = chunk
                break
    if kind is None:
        return None
    cfg = wa_config()
    apps_res = phone.apps()
    apps = apps_res.get("apps", []) if apps_res.get("ok") else []

    if kind == "send_whatsapp":
        return _do_send(executed_task, phone, confirm_fn, apps, cfg, is_protected_fn,
                        verbose=verbose, log_path=log_path)
    if kind == "open_whatsapp_chat":
        return _do_open_chat(rest, phone, confirm_fn, apps, cfg)
    return _do_read(executed_task, rest, phone, confirm_fn, is_protected_fn)


def _choose_package(apps, cfg, confirm_fn):
    """اختيار حزمة واتساب — إن وجد الاثنان بلا تفضيل نسأل مرة"""
    pkg, found, ask = resolve_app(apps, cfg.get("default_app"))
    if not found:
        return None, "لا يوجد واتساب مثبت — لا أستطيع تنفيذ الأمر."
    if ask:
        names = "بيزنس (WhatsApp Business)" if found[0] == WA_PACKAGES[0] else "العادي"
        names2 = "بيزنس (WhatsApp Business)" if found[1] == WA_PACKAGES[0] else "العادي"
        question = "عندك واتسابان: {} و {} — أيهما أستخدم؟".format(names, names2)
        if confirm_fn is not None and confirm_fn("أيهما أستخدم؟ " + question):
            # نعم على السؤال = استخدم الأول (البيزنس إن كان موجوداً)
            pkg = found[0]
        else:
            pkg = found[1]
    return pkg, None


def _do_send(task, phone, confirm_fn, apps, cfg, is_protected_fn,
             verbose=False, log_path=None):
    """مسار الإرسال الكامل — كل قواعد الأمان قبل أي ضغطة إرسال"""
    contact_query, message = parse_send(task)
    if not contact_query:
        return {"success": False, "layer": "واتساب",
                "summary": "لم أفهم المستلم — قل: ابعت لـ<الاسم> على واتساب: <الرسالة>"}
    if not message:
        return {"success": False, "layer": "واتساب",
                "summary": "ما هي الرسالة؟ قل: ابعت لـ{} على واتساب: <نص الرسالة>".format(contact_query)}

    # حماية: إرسال داخل تطبيق محروس (بنك) — مستحيل أصلاً لأننا نفتح واتساب، لكن لا لقطات
    is_protected_fn = is_protected_fn or (lambda p: False)

    # ١) المستلم: الأسماء البديلة عولجت قبل هذا (أمي → رقم) — إن صار رقماً نستخدمه مباشرة
    recipient_number = None
    recipient_label = contact_query
    contacts = []
    try:
        contacts = phone.contacts() or []
    except Exception:
        contacts = []
    if is_valid_number(contact_query):
        recipient_number = digits_only(contact_query)
    else:
        best, close = match_contact(contact_query, contacts)
        if best is None and close:
            # غموض: نسأل «أيهما تقصد؟»
            names = " أو ".join(str(c.get("name")) for c in close[:2])
            if confirm_fn is None:
                return {"success": False, "layer": "واتساب",
                        "summary": "الاسم غامض: {} — حدد الاسم كاملاً".format(names)}
            if confirm_fn("أيهما تقصد: {}؟".format(names)):
                best = close[0]
            else:
                best = close[1] if len(close) > 1 else close[0]
        if best is not None:
            recipient_number = digits_only(best.get("number", ""))
            recipient_label = str(best.get("name") or contact_query)
        else:
            return {"success": False, "layer": "واتساب",
                    "summary": "لم أجد جهة اتصال باسم «{}» — أضفه في user_aliases "
                               "في config.json أو منح صلاحية جهات الاتصال".format(contact_query)}
    if not is_valid_number(recipient_number or ""):
        return {"success": False, "layer": "واتساب",
                "summary": "رقم «{}» غير صالح أو غير موجود — لم أرسل شيئاً".format(recipient_label)}

    # ٢) التأكيد الإلزامي: قراءة المستلم والرسالة حرفياً — لا إرسال بلا نعم
    # (قبل حد الإرسال — الرفض لا يستهلك حصة الحد، الحد للرسائل المرسلة فعلاً)
    question = confirmation_text(recipient_label, message)
    print(question)
    if confirm_fn is not None:
        ok_confirm = bool(confirm_fn(question))
    else:
        import security
        ok_confirm = security.confirm(question)
    if not ok_confirm:
        log_send(log_path or _default_log_path(), recipient_label, False,
                 "", "refused_by_user")
        return {"success": False, "layer": "واتساب", "summary": "ألغيت الإرسال بطلبك."}

    # ٣) حدود الإرسال — منع قبل أي حركة (رسائل مرسلة فعلاً لا المحاولات)
    limiter = _rate_limiter()
    if not limiter.allow():
        return {"success": False, "layer": "واتساب",
                "summary": "تجاوزنا حد الإرسال ({}/دقيقة و {}/ساعة) — انتظر قليلاً لسلامتك.".format(
                    limiter.max_per_minute, limiter.max_per_hour)}

    # ٤) الحزمة
    pkg, err_msg = _choose_package(apps, cfg, confirm_fn)
    if pkg is None:
        return {"success": False, "layer": "واتساب", "summary": err_msg}

    # ٥) الإستراتيجية أ: رابط wa.me الرسمي بالرسالة مكتوبة مسبقاً
    url = build_wa_me_url(recipient_number, message)
    if url is None:
        return {"success": False, "layer": "واتساب",
                "summary": "الرقم غير صالح لبناء الرابط — لم أرسل شيئاً."}
    open_res = phone.do("open_url", {"url": url}, timeout=25)
    if not open_res.get("ok"):
        # بديل: فتح التطبيق ثم البحث عن المستلم في الشجرة
        if verbose:
            print("    (واتساب) فشل الرابط — البديل: فتح التطبيق والبحث")
        phone.do("open_app", {"app": pkg}, timeout=25)
        phone.do("wait", {"ms": 1500})
        find_res = phone.do("find_and_click", {"text": recipient_label}, timeout=20)
        if not find_res.get("ok"):
            return {"success": False, "layer": "واتساب",
                    "summary": "لم أفتح محادثة «{}» — لم أجد الاسم في الشجرة".format(recipient_label)}
        phone.do("wait", {"ms": 800})
        type_res = phone.do("type", {"text": message}, timeout=20)
        if not type_res.get("ok"):
            return {"success": False, "layer": "واتساب",
                    "summary": "لم أكتب الرسالة — حقل الإدخال غير جاهز"}
    else:
        phone.do("wait", {"ms": 1500})

    # ٦) زر الإرسال — معرّف المورد أولاً ثم الوصف/النص بعدة لغات
    send_args = {
        "res": SEND_BUTTON_RES,
        "texts": list(SEND_BUTTON_LABELS),
    }
    send_res = phone.do("wa_press_send", send_args, timeout=25)
    if not send_res.get("ok"):
        log_send(log_path or _default_log_path(), recipient_label, False,
                 pkg, str(send_res.get("error", ""))[:100])
        return {"success": False, "layer": "واتساب",
                "summary": "لم أضغط زر الإرسال: {} — لا أؤكد أن الرسالة أُرسلت.".format(
                    str(send_res.get("error", ""))[:80])}

    # ٧) التحقق بعد الإرسال: هل الرسالة ظهرت في المحادثة؟ (نقول الفشل كما هو)
    phone.do("wait", {"ms": 1200})
    verified = False
    try:
        chat = phone.do("read_chat", {"limit": 5}, timeout=20)
        if chat.get("ok"):
            from matcher import normalize as _norm
            nmsg = _norm(message)[:40]
            for m in chat.get("messages", []):
                if nmsg and nmsg in _norm(str(m)):
                    verified = True
                    break
    except Exception:
        verified = False

    # ٨) السجل — بلا نص الرسالة أبداً
    logged = log_send(log_path or _default_log_path(), recipient_label, verified, pkg)
    summary = "أرسلت إلى «{}» ✓".format(recipient_label) if verified else \
        "ضغطت إرسال لكن لم أتحقق من ظهور الرسالة في المحادثة — راجعها بنفسك."
    if not logged:
        summary += " (تعذر كتابة السجل)"
    return {"success": verified, "layer": "واتساب", "summary": summary}


def _do_open_chat(rest, phone, confirm_fn, apps, cfg):
    """فتح محادثة باسم — رابط wa.me بالرقم (بلا رسالة) أو البحث في الشجرة"""
    query = (rest or "").strip()
    if not query:
        return {"success": False, "layer": "واتساب",
                "summary": "من أفتح المحادثة؟ قل: افتح محادثة <الاسم>"}
    pkg, err_msg = _choose_package(apps, cfg, confirm_fn)
    if pkg is None:
        return {"success": False, "layer": "واتساب", "summary": err_msg}

    number = None
    label = query
    if is_valid_number(query):
        number = digits_only(query)
    else:
        try:
            contacts = phone.contacts() or []
        except Exception:
            contacts = []
        best, close = match_contact(query, contacts)
        if best is None and close and confirm_fn is not None:
            names = " أو ".join(str(c.get("name")) for c in close[:2])
            if confirm_fn("أيهما تقصد: {}؟".format(names)):
                best = close[0]
            elif len(close) > 1:
                best = close[1]
        if best is not None:
            number = digits_only(best.get("number", ""))
            label = str(best.get("name") or query)
    url = build_wa_me_url(number) if number else None
    if url:
        res = phone.do("open_url", {"url": url}, timeout=25)
        if res.get("ok"):
            return {"success": True, "layer": "واتساب",
                    "summary": "فتحت محادثة «{}».".format(label)}
    # البديل: فتح التطبيق ثم البحث
    phone.do("open_app", {"app": pkg}, timeout=25)
    phone.do("wait", {"ms": 1500})
    find = phone.do("find_and_click", {"text": query}, timeout=20)
    if find.get("ok"):
        return {"success": True, "layer": "واتساب",
                "summary": "فتحت محادثة «{}» عبر البحث في التطبيق.".format(query)}
    return {"success": False, "layer": "واتساب",
            "summary": "لم أجد محادثة «{}» — أعد المحاولة بالاسم كما في جهات الاتصال".format(query)}


def _do_read(task, rest, phone, confirm_fn, is_protected_fn):
    """
    قراءة آخر رسالة: من المحادثة المفتوحة أو من قارئ الإشعارات (باسم شخص).
    داخل تطبيق محروس → لا قراءة صوتية بلا تأكيد (قاعدة السرعة رقم 3).
    """
    is_protected_fn = is_protected_fn or (lambda p: False)
    # من الإشعارات عند ذكر اسم: «اقرأ آخر رسالة من أمي»
    if rest:
        try:
            notes_res = phone.notifications(limit=30)
        except Exception:
            notes_res = {}
        items = notes_res.get("notifications", []) if notes_res.get("ok") else []
        found = message_from_notifications(items, contact_query=rest)
        if found:
            texts = [("{}: {}".format(m["from"], m["text"]) if m["text"] else m["from"])
                     for m in found[:3]]
            summary = summarize_read(texts, contact_label=rest,
                                     is_protected=is_protected_fn("com.whatsapp"))
            return {"success": True, "layer": "واتساب", "summary": summary}
        # لا إشعار بالاسم — نقرأ المحادثة المفتوحة إن واتساب مفتوح
        chat = phone.do("read_chat", {"limit": 5}, timeout=20)
        if chat.get("ok") and chat.get("messages"):
            active = str(chat.get("package", ""))
            if is_protected_fn(active):
                return {"success": False, "layer": "واتساب",
                        "summary": "المحادثة داخل تطبيق محروس — لا أقرأها صوتاً بلا تأكيدك."}
            summary = summarize_read(chat.get("messages", []), contact_label=rest)
            return {"success": True, "layer": "واتساب", "summary": summary}
        return {"success": False, "layer": "واتساب",
                "summary": "لا رسالة من «{}» في الإشعارات — افتح المحادثة ثم قل: اقرأ المحادثة".format(rest)}
    # بلا اسم: المحادثة المفتوحة الآن
    chat = phone.do("read_chat", {"limit": 5}, timeout=20)
    if not chat.get("ok"):
        return {"success": False, "layer": "واتساب",
                "summary": "افتح محادثة واتساب أولاً ثم قل: اقرأ المحادثة"}
    active = str(chat.get("package", ""))
    if is_protected_fn(active):
        return {"success": False, "layer": "واتساب",
                "summary": "المحادثة داخل تطبيق محروس — لا أقرأها صوتاً بلا تأكيدك."}
    summary = summarize_read(chat.get("messages", []))
    return {"success": True, "layer": "واتساب", "summary": summary}


def _default_log_path():
    """ملف سجل الإرسال داخل مجلد بيانات إيكو (لا يخرج من الهاتف)"""
    import paths
    return os.path.join(paths.DATA_DIR, "whatsapp_sends.log")
