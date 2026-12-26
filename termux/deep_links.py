# -*- coding: utf-8 -*-
"""
الميزة 2 — الروابط العميقة (Deep Links): مسار سريع محلي بالكامل قبل شجرة العناصر.

اتصال، واتساب، SMS، فتح رابط، مشاركة نص:
  «اتصل على أحمد»          → ACTION_CALL بـ tel: (بلا إذن: احتياط ACTION_DIAL)
  «أرسل واتساب لـ X: Y»     → رابط wa.me الرسمي بالنص مُعبأً (بلا إرسال تلقائي)
  «أرسل رسالة لـ X: Y»      → ACTION_SENDTO بـ smsto: (تطبيق الرسائل والنص جاهز)
  «افتح youtube.com»        → ACTION_VIEW
  «شارك نص …»               → ACTION_SEND (قائمة المشاركة)

قواعد صارمة:
  - كل طلب للتطبيق يمر بترويسة X-Eiko-Token عبر phone.py — لا استثناء.
  - لا صور شاشة ولا جهات اتصال ولا أرقام تخرج من الهاتف إطلاقاً.
  - حلقة جهات الاتصال محلية: نقطة /contacts المقترنة (أو termux-contact-list احتياطاً).
  - كل مسار يُسجَّل في logs/performance.log بطبقة «رابط» (performance.py).
  - المسار الناجح يُخزَّن في الذاكرة (learning.save) ليُعاد من الطبقة (أ) في < 50ms.
  - الاسم غير موجود → سؤال توضيح صريح، لا تخمين أبداً.
"""
import re
import time
import urllib.parse

import performance
import phone
from matcher import normalize
from matcher.fuzzy import similarity

# ------------------------------------------------ استعلام الإعدادات (اختيارية)
try:
    import security
except Exception:  # noqa: F401 — security متاح داخل المستودع دوماً؛ الحماية للاختبارات
    security = None


def _cfg(key, default):
    """قراءة مفتاح من config.json (قسم deep_links) بقيمة افتراضية آمنة"""
    try:
        if security is not None:
            section = security.CONFIG.get("deep_links") or {}
            return section.get(key, default)
    except Exception:
        pass
    return default


# ---------------- الصيغ النقية (تُختبر بلا هاتف) ----------------

# «اتصل على أحمد» / «اتصل بـأحمد» / «كلم أحمد» / «اتصل على 06xxxxxxxx»
_CALL_RE = re.compile(
    r"^(?:اتصل|اتصال|كلم|call|dial)\s+(?:على\s+|بـ\s*|ب\s+|الى\s+|إلى\s+|مع\s+|رقم\s+)?(.+)$",
    re.IGNORECASE)

# «أرسل واتساب لـ أحمد: كيف حالك» / «ابعت واتساب لأحمد يقول كيف حالك» / «ارسل واتساب لاحمد: مرحبا»
_WHATSAPP_RE = re.compile(
    r"^(?:أرسل|ارسل|ابعت|ابعث|send)\s+(?:واتساب|واتس|whatsapp|wa)\s*"
    r"(?:لـ|ل|الى|إلى|to|for)?\s*(?P<to>[^:،,]+?)\s*(?:[:：]\s*(?P<msg>.+))?$",
    re.IGNORECASE)

# «أرسل رسالة لـ أحمد: مرحبا» / «ابعت رسالة لاحمد»
_SMS_RE = re.compile(
    r"^(?:أرسل|ارسل|ابعت|ابعث|send)\s+(?:رسالة|رساله|رسائل|sms|message)\s*"
    r"(?:لـ|ل|الى|إلى|to)?\s*(?P<to>[^:،,]+?)\s*(?:[:：]\s*(?P<msg>.+))?$",
    re.IGNORECASE)

# «شارك هذا النص» / «شير نص مرحبا»
_SHARE_RE = re.compile(r"^(?:شارك|شاركي|شير|share)\s+(?:نص\s+|النص\s+)?(.+)$", re.IGNORECASE)

# «افتح X» حيث X رابط — يُحكم عليه بـ helpers.looks_like_url
_OPEN_RE = re.compile(r"^(?:افتح|فتح|شغل|شغّل|روح|open|launch|go\s+to)\s+(.+)$", re.IGNORECASE)


def _clean_name(value):
    """تنظيف اسم المستلم من حروف الجر الزائدة وألف التعريف"""
    v = (value or "").strip().strip(" ،,.؟?«»\\\"'")
    v = re.sub(r"^(?:ال|و|ثم|بـ|ب|في|على|من|الى|إلى|رقم)\s+", "", v).strip()
    return v


def parse_call(text):
    """«اتصل على X» / «كلم X» → الاسم أو الرقم، أو None. دالة نقية."""
    m = _CALL_RE.search((text or "").strip())
    if not m:
        return None
    target = _clean_name(m.group(1))
    if not target:
        return None
    # «كلم أحمد على واتساب» ليس أمر اتصال هاتفي — لا نستبق مهارة واتساب
    if re.search(r"واتس|واتساب|whatsapp", target, re.IGNORECASE):
        return None
    return target


def parse_whatsapp(text):
    """«أرسل واتساب لـ X: Y» → (المستلم، النص) أو None. دالة نقية."""
    m = _WHATSAPP_RE.search((text or "").strip())
    if not m:
        return None
    to = _clean_name(m.group("to"))
    if not to:
        return None
    return to, (m.group("msg") or "").strip()


def parse_sms(text):
    """«أرسل رسالة لـ X: Y» → (المستلم، النص) أو None. دالة نقية."""
    m = _SMS_RE.search((text or "").strip())
    if not m:
        return None
    to = _clean_name(m.group("to"))
    if not to:
        return None
    return to, (m.group("msg") or "").strip()


def parse_share(text):
    """«شارك X» → النص أو None. دالة نقية."""
    m = _SHARE_RE.search((text or "").strip())
    if not m:
        return None
    value = m.group(1).strip()
    return value or None


def parse(task, looks_like_url=None):
    """
    تحليل أمر إلى نوع رابط عميق — دالة نقية (تُختبر بلا هاتف).
    يرجع {"kind": call|whatsapp|sms|share|open_url, "args": {...}} أو None.
    """
    t = (task or "").strip()
    if not t:
        return None
    looks = looks_like_url or _default_looks_like_url

    wa = parse_whatsapp(t)
    if wa:
        return {"kind": "whatsapp", "args": {"recipient": wa[0], "message": wa[1]}}

    sms = parse_sms(t)
    if sms:
        return {"kind": "sms", "args": {"recipient": sms[0], "message": sms[1]}}

    share = parse_share(t)
    if share:
        return {"kind": "share", "args": {"text": share}}

    call = parse_call(t)
    if call:
        return {"kind": "call", "args": {"target": call}}

    m = _OPEN_RE.search(t)
    if m:
        value = m.group(1).strip()
        if looks(value):
            return {"kind": "open_url", "args": {"url": value}}
    return None


def _default_looks_like_url(value):
    try:
        import helpers
        return bool(helpers.looks_like_url(value))
    except Exception:
        return False


# ---------------- حل الأسامي والأرقام ----------------

def is_digits(value):
    """هل القيمة رقم هاتف مباشر؟ (٠-٩ و0-9 و+ والفواصل) — دالة نقية"""
    v = str(value or "").strip()
    if not v:
        return False
    # توحيد الأرقام العربية ٠١٢٣٤٥٦٧٨٩ → 0123456789
    v = v.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return bool(re.match(r"^[+\d][\d\s\-()]{2,}$", v))


def _normalize_digits(number):
    """تنظيف رقم هاتف: توحيد الأرقام العربية وإبقاء + والأرقام فقط"""
    v = str(number or "").translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return re.sub(r"[^+\d]", "", v)


def resolve_contact(name, contacts, min_similarity=None):
    """
    مطابقة اسم على قائمة جهات الاتصال [{name, number}] — دالة نقية.
    يرجع (الجهة أو None, سبب الفشل أو None): تطابق تام ثم أعلى تشابه فوق الحد.
    سبب الفشل: "غير موجود" أو "ملتبس" (تطابقان متقاربان — نسأل بدل التخمين).
    """
    threshold = float(min_similarity if min_similarity is not None
                      else _cfg("contact_match_min", 0.6))
    nq = normalize(name or "")
    if not nq or not contacts:
        return None, "لا جهات اتصال متاحة للبحث"
    best, best_score = None, 0.0
    second_score = 0.0
    for c in contacts:
        cname = str(c.get("name", ""))
        score = similarity(nq, normalize(cname))
        if score > best_score:
            second_score = best_score
            best, best_score = c, score
        elif score > second_score:
            second_score = score
    if best_score >= 0.999:
        return best, None
    if best_score >= threshold and (best_score - second_score) >= 0.15:
        return best, None
    if best_score >= threshold:
        return None, "ملتبس بين أسماء متقاربة — أيهم تقصد؟"
    return None, "لم أجد جهة اتصال بهذا الاسم"


# ---------------- الروابط (بناء — نقية) ----------------

def build_wa_url(number, message="", base=None):
    """رابط wa.me الرسمي بالنص مُرمّزاً (يدعم العربية كاملة) — دالة نقية."""
    digits = _normalize_digits(number)
    if not base:
        base = _cfg("whatsapp_base", "https://wa.me")
    base = str(base).rstrip("/")
    url = "{}/{}".format(base, digits)
    if message:
        url += "?text=" + urllib.parse.quote(str(message))
    return url


def build_smsto_uri(number):
    """عنوان smsto: للرقم — دالة نقية."""
    return "smsto:" + urllib.parse.quote(_normalize_digits(number), safe="+")


# ---------------- التنفيذ (يحتاج الهاتف عبر phone) ----------------

def _resolve_number(target, phone_mod):
    """
    تحويل اسم/رقم إلى رقم هاتف عبر جهات الاتصال المقترنة.
    يرجع (الرقم أو None, رسالة السؤال عند الفشل).
    الرقم المباشر يُستخدم كما هو — لا بحث ولا تخمين.
    """
    if is_digits(target):
        return _normalize_digits(target), None
    try:
        contacts = phone_mod.contacts(query=str(target), limit=50)
    except Exception:
        contacts = []
    contact, reason = resolve_contact(target, contacts)
    if contact:
        number = _normalize_digits(contact.get("number", ""))
        return number, None
    if reason == "ملتبس بين أسماء متقاربة — أيهم تقصد؟":
        return None, "الاسم ملتبس بين جهات متقاربة — أيهم تقصد بالاسم الكامل؟"
    return None, "لم أجد «{}» في جهات اتصالك — جرّب الرقم مباشرة أو الاسم الكامل".format(target)


def execute_call(target, phone_mod=None):
    """«اتصل على X» → ACTION_CALL بـ tel: عبر التطبيق (احتياط DIAL داخلياً في Kotlin)."""
    pm = phone_mod or phone
    number, question = _resolve_number(target, pm)
    if number is None:
        return {"ok": False, "needs_clarification": True, "error": question or "لم أجد الرقم"}
    res = pm.do("call", {"number": number})
    executed = [{"action": "call", "args": {"number": number}}]
    res["executed"] = executed
    return res


def execute_whatsapp(recipient, message, phone_mod=None):
    """«أرسل واتساب لـ X: Y» → فتح محادثة X في واتساب بالنص مُعبأً (wa.me)."""
    pm = phone_mod or phone
    number, question = _resolve_number(recipient, pm)
    if number is None:
        return {"ok": False, "needs_clarification": True, "error": question or "لم أجد الرقم"}
    url = build_wa_url(number, message)
    res = pm.do("open_url", {"url": url})
    executed = [{"action": "open_url", "args": {"url": url}}]
    res["executed"] = executed
    return res


def execute_sms(recipient, message, phone_mod=None):
    """«أرسل رسالة لـ X: Y» → تطبيق الرسائل مفتوح والنص مُعبأ (ACTION_SENDTO smsto:)."""
    pm = phone_mod or phone
    number, question = _resolve_number(recipient, pm)
    if number is None:
        return {"ok": False, "needs_clarification": True, "error": question or "لم أجد الرقم"}
    res = pm.do("sms", {"number": number, "message": message or ""})
    executed = [{"action": "sms", "args": {"number": number, "message": message or ""}}]
    res["executed"] = executed
    return res


def execute_share(text, phone_mod=None):
    """«شارك X» → قائمة المشاركة (ACTION_SEND)."""
    pm = phone_mod or phone
    res = pm.do("share_text", {"text": text})
    res["executed"] = [{"action": "share_text", "args": {"text": text}}]
    return res


def execute_open_url(url, phone_mod=None):
    """«افتح <رابط>» → ACTION_VIEW عبر التطبيق (المخططات المسموحة فقط داخله)."""
    pm = phone_mod or phone
    res = pm.do("open_url", {"url": url})
    res["executed"] = [{"action": "open_url", "args": {"url": url}}]
    return res


_EXECUTORS = {
    "call": lambda a, pm: execute_call(a["target"], pm),
    "whatsapp": lambda a, pm: execute_whatsapp(a["recipient"], a.get("message", ""), pm),
    "sms": lambda a, pm: execute_sms(a["recipient"], a.get("message", ""), pm),
    "share": lambda a, pm: execute_share(a["text"], pm),
    "open_url": lambda a, pm: execute_open_url(a["url"], pm),
}


def handle(task, phone=phone, confirm_fn=None, verbose=False):
    """
    نقطة دخول الطبقة من eiko.py: يرجع قاموس نتيجة أو None إن لم يكن الأمر
    رابطاً عميقاً. يمر بالتأكيد الأمني القياسي (security.check_command في
    eiko.run_task قبل الوصول هنا) ثم ينفّذ ويسجّل و يخزّن المسار الناجح.
    """
    if not _cfg("enabled", True):
        return None  # الروابط العميقة معطلة من config — نتجاوز الطبقة
    parsed = parse(task)
    if parsed is None:
        return None
    kind = parsed["kind"]
    args = parsed["args"]
    t0 = time.time()
    res = _EXECUTORS[kind](args, phone)
    ms = (time.time() - t0) * 1000
    ok = bool(res.get("ok"))
    executed = res.pop("executed", [])

    if ok:
        summary = str(res.get("detail", "تم تنفيذ {} ".format(kind)))
    elif res.get("needs_clarification"):
        summary = str(res.get("error", "لم أجد الهدف"))
    else:
        summary = str(res.get("error", "تعذر التنفيذ"))

    # قياس الأداء بالطبقة «رابط» — نفس آلية performance.py لكل المسارات
    try:
        performance.log_run(task, "رابط", ms, ok, len(executed),
                            "deep link: {}".format(kind))
    except Exception:
        pass

    # v2 القسم 13.4 — تدقيق الأنواع الحساسة في logs/audit.log
    if kind in ("call", "sms", "whatsapp", "share"):
        try:
            import audit
            audit.log("deep_link:" + kind, args, ok,
                      summary[:200] if isinstance(summary, str) else "")
        except Exception:
            pass

    # تخزين المسار الناجح في الذاكرة (الطبقة أ تعيده لاحقاً في < 50ms)
    if ok and executed:
        try:
            import learning
            learning.save(task, executed, True)
        except Exception:
            pass

    if verbose:
        print("[رابط عميق: {}] {} → {} ({:.0f}ms)".format(
            kind, args, "نجاح" if ok else "فشل", ms))
    return {"success": ok, "summary": summary, "layer": "رابط", "kind": kind,
            "steps": executed}
