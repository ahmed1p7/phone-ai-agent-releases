# -*- coding: utf-8 -*-
"""
الأمان في إيكو (الخطوة 8):
- قائمة التطبيقات المحمية (بنوك ومحافظ) — قابلة للتعديل من config.json
- قائمة ممنوعة نهائياً / قائمة مسموحة
- طلب تأكيد قبل: إرسال، حذف، دفع، شراء، كلمات المرور… (confirm_words)
- كلمات تفتيش في نص الأمر ترفضه فوراً (blocked_words مثل الفرمت)
- لا اتصال إنترنت في الوكيل — الرؤية السحابية مطفأة افتراضياً (cloud_vision)
- كل البيانات في /sdcard/Eiko/ فقط (data_dir)
"""
import json
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(HERE, "config.json")

DEFAULTS = {
    # مجلد البيانات: كل ملفات إيكو (قواعد، سجلات، لقطات، نماذج) هنا فقط
    "data_dir": "/sdcard/Eiko",
    # مفتاح ميزة الرؤية السحابية (الطبقة د): مطفأ افتراضياً —
    # مسار التشغيل بلا أي اتصال خارجي. يشغّلها المستخدم يدوياً وقت الحاجة فقط.
    "cloud_vision": False,
    # فارغة = كل التطبيقات مسموحة. لو وضعت أسماء حزم هنا:
    # فالتطبيقات خارجها تحتاج تأكيداً قبل الفتح.
    "allowed_apps": [],
    # ممنوعة نهائياً — انسخ اسم الحزمة من قائمة /apps وضعها هنا.
    "blocked_apps": [],
    # تطبيقات محمية (بنوك، محافظ، تطبيقات حساسة): ممنوعة على الوكيل مثل
    # السوداء القاتمة — ضع فيها أسماء حزم تطبيقاتك البنكية بالضبط كما
    # تظهر في GET /apps ثم راجعها كلما ثبّتت تطبيقاً مالياً جديداً.
    "protected_apps": [],
    # أي من هذه الكلمات في نص الأمر أو في نص يوشك الوكيل لكتابته → طلب تأكيد.
    # (الوحدة 0 — قائمة موسعة عربية + إنجليزية: الصوت قد يسمع الأمر من التلفاز
    # أو شخص آخر، لذا كل فعل حساس يطلب تأكيداً صوتياً/نصياً قبل التنفيذ).
    "confirm_words": [
        # عربية — حذف
        "حذف", "احذف", "امسح", "إلغاء",
        # عربية — إرسال ورسائل
        "إرسال", "ارسال", "ارسل", "ابعث", "ابعت", "رسالة",
        # عربية — اتصال
        "اتصل", "اتصال", "كلم", "مكالمة", "اتصالي ب", "اتصلي ب",
        # عربية — مال وتحويل وشراء
        "تحويل", "حول", "دفع", "ادفع", "شراء", "شحن", "رصيد",
        # عربية — كلمات المرور
        "كلمة المرور", "الرقم السري",
        # إنجليزية — نفس الأفعال (الأوامر المختلطة عربي/إنجليزي)
        "send", "text", "message", "call", "dial",
        "pay", "buy", "purchase", "transfer", "delete", "remove",
    ],
    # أي من هذه الكلمات في نص الأمر → رفض فوري.
    "blocked_words": ["فرمت", "فورمات", "فرمته"],
    # أقصى عدد خطوات لأي طبقة نموذج في المهمة الواحدة (حماية من الدوران اللانهائي).
    "max_steps": 12,
    # حد التشابه لإعادة استخدام مهمة محفوظة (0.85 = تشابه 85%).
    "replay_similarity": 0.85,
    # الطبقة (ج): النموذج النصي المحلي Qwen2.5-1.5B (gguf) عبر llama.cpp
    "local_text_model": "/sdcard/Eiko/models/qwen2.5-1.5b-instruct-q4_k_m.gguf",
    # الطبقة (هـ): نموذج الرؤية المحلي Qwen2-VL-2B + ملف الإسقاط البصري mmproj
    "local_vision_model": "/sdcard/Eiko/models/qwen2-vl-2b-instruct-q4_k_m.gguf",
    "local_vision_mmproj": "/sdcard/Eiko/models/mmproj-qwen2-vl-2b.gguf",
    # أمر خادم llama.cpp (يبنى من المصدر في Termux) ومنفذا الطبقتين المحليتين
    "llama_server_cmd": "llama-server",
    "llama_port_text": 8081,
    "llama_port_vision": 8082,
    # M1 — محركات التعرف على الكلام وتوجيه اللغة (تفاصيلها في asr.py)
    "asr": {
        "engine": "termux",            # termux | vosk | whisper | auto
        "language": "ar",              # تمرر للمحرك إن كان يدعم تحديدها
        "termux_language_args": None,  # تثبيت يدوي مثل ["-l", "ar"]
        "vosk_model": "/sdcard/Eiko/models/vosk-ar-0.15",
        "whisper_model": "/sdcard/Eiko/models/ggml-base.bin",
        "cooldown_s": 1.2,             # تهدئة بين نوافذ الاستماع
        "cooldown_max_s": 6.0,
    },
    # M2 — الوكيل الدائم: منفذ نقطة نهاية الأوامر وحد كتم الصوت للبطارية
    "daemon_port": 8090,
    "voice_battery_min": 15,
    # M4 — أسماء بديلة للتطبيقات (عربي↔حزمة) للمطابقة الأسرع والأدق
    "apps_aliases": {},
    # M7B — أسماء المستخدم البديلة: «أمي» → رقم/اسم جهة اتصال
    "user_aliases": {},
    # الجزء 4 — مهارة واتساب: حدود إرسال منخفضة افتراضياً والتطبيق الافتراضي
    "whatsapp": {
        "default_app": "ask",      # business | regular | ask (يُسأل مرة عند وجود الاثنين)
        "max_per_minute": 3,       # لا جماعي ولا بث — حدود صارمة قابلة للتعديل
        "max_per_hour": 10,
    },
}


def load_config():
    config = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            user = json.load(f)
        config.update(user)
    except FileNotFoundError:
        # أول تشغيل: نكتب ملف الإعدادات ليعدله المستخدم
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
    except json.JSONDecodeError:
        print("تحذير: config.json فيه خطأ JSON — سنستخدم الإعدادات الافتراضية.")
    return config


CONFIG = load_config()


# إزالة التشكيل قبل المطابقة حتى يُكتشف «إِرْسَال» المُشَكّل مثل «إرسال"
_DIACRITICS = re.compile(r"[\u064B-\u065F\u0670\u06D6-\u06ED]")


def strip_diacritics(text):
    """إزالة علامات التشكيل العربية من النص (للمطابقة فقط)"""
    return _DIACRITICS.sub("", text or "")


def _contains(haystack, needle):
    h = strip_diacritics(haystack or "").lower()
    n = strip_diacritics(needle or "").lower()
    return n in h


def check_command(task):
    """
    فحص نص الأمر قبل بدء المهمة.
    يرجع (القرار, السبب): القرار "allow" أو "ask" أو "deny"
    """
    for word in CONFIG.get("blocked_words", []):
        if _contains(task, word):
            return "deny", "الأمر يحتوي كلمة ممنوعة: «{}»".format(word)
    for word in CONFIG.get("confirm_words", []):
        if _contains(task, word):
            return "ask", "الأمر يتضمن إجراءً حساساً: «{}»".format(word)
    return "allow", ""


def _app_in_list(app_query, app_list):
    """هل اسم التطبيق/الحزمة يطابق أحد عناصر القائمة؟ (بكلا الاتجاهين)"""
    q = (app_query or "").lower()
    if not q:
        return None
    for item in app_list:
        it = str(item).lower()
        if it and (it in q or q in it):
            return item
    return None


def check_app(app_query):
    """
    فحص فتح تطبيق. يرجع (القرار, السبب).
    - قائمة الممنوعة → رفض فوري.
    - المحروسة (بنوك/محافظ — protected_apps أو فئة banking من سجل M4) →
      تأكيد صوتي إلزامي (ask) + تسجيل — لا رفض قاطعاً: تفتحها أنت بكلمة نعم.
    - القائمة البيضاء فارغة → سماح.
    - القائمة البيضاء ممتلئة والتطبيق خارجها → طلب تأكيد.
    """
    hit = _app_in_list(app_query, CONFIG.get("blocked_apps", []))
    if hit:
        return "deny", "التطبيق «{}» في القائمة الممنوعة".format(app_query)
    if is_protected(app_query):
        return "ask", "التطبيق «{}» محروس (بنك/محفظة) — يلزم تأكيدك الصوتي لفتحه، " \
               "ولن تُلتقط شاشته ولن يُكتب داخله".format(app_query)
    allowed = CONFIG.get("allowed_apps", [])
    if allowed:
        hit = _app_in_list(app_query, allowed)
        if hit:
            return "allow", ""
        return "ask", "التطبيق «{}» ليس في قائمة التطبيقات المسموحة".format(app_query)
    return "allow", ""


def is_protected(app_query):
    """
    هل التطبيق محروس؟ قائمة protected_apps اليدوية + فئة banking من سجل
    التطبيقات (M4 — تصنيف تلقائي للبنوك والمحافظ) + الحزم المسجلة محروسة.
    """
    if _app_in_list(app_query, CONFIG.get("protected_apps", [])):
        return True
    try:
        import app_registry
        if app_registry.is_protected_category(
                app_registry.categorize(str(app_query), "")):
            return True
        if str(app_query) in app_registry.list_protected():
            return True
    except Exception:
        pass
    return False


def check_action(action, args, active_package=None):
    """
    فحص إجراء أثناء التنفيذ. يرجع (القرار, السبب).
    M4 — داخل تطبيق محروس (بنك/محفظة): لا لقطات شاشة ولا كتابة أبداً.
    """
    args = args or {}
    if action == "open_app":
        app = args.get("app", args.get("package", ""))
        return check_app(str(app))
    if active_package and is_protected(active_package):
        if action in ("screenshot",):
            return "deny", "لا لقطات شاشة داخل تطبيق محروس ({})".format(active_package)
        if action == "type":
            return "deny", "لا كتابة داخل تطبيق محروس ({})".format(active_package)
    if action == "type":
        text = str(args.get("text", ""))
        for word in CONFIG.get("confirm_words", []):
            if _contains(text, word):
                return "ask", "النص الموشك على الكتابة يتضمن «{}»".format(word)
    return "allow", ""


def confirm(question):
    """
    طلب تأكيد كتابي من المستخدم في الوضع النصي.
    يرجع True عند الموافقة.
    """
    try:
        answer = input("تأكيد مطلوب — {}. للموافقة اكتب (نعم) ثم Enter: ".format(question)).strip()
    except EOFError:
        return False
    return answer in ("نعم", "ن", "ايوه", "ايه", "y", "yes", "أوكي", "اوكي")
