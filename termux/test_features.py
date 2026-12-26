# -*- coding: utf-8 -*-
"""
اختبارات الميزات الجديدة (1-7) — التشغيل بلا هاتف وبلا إنترنت وبلا نماذج:
    python test_features.py
مثل test_units.py تماماً: مجلد بيانات مؤقت + ملف أسرار مؤقت + دوال نقية
تماماً كما تختبرها في test_units.py (65 اختباراً) — هنا اختبارات الميزات:
  1) الإقران من .env (--connect)   2) الروابط العميقة (اتصال/واتساب/رسائل/مشاركة)
  4) سياق الشاشة «شنو على الشاشة؟» 5) واجهة daemon.py    6) الأوامر المركبة
  7) حلقة الانعكاس (reflections) وتخزين مسارات الروابط في الذاكرة
"""
import os
import sys
import tempfile

# مجلد بيانات مؤقت للاختبارات حتى لا نلمس /sdcard ولا بيانات حقيقية
TEST_DATA = tempfile.mkdtemp(prefix="eiko_feat_")
os.environ["EIKO_DATA_DIR"] = TEST_DATA
# ملف أسرار مؤقت — لا نلمس ~/eiko/secrets.json الحقيقي
TEST_SECRETS = os.path.join(TEST_DATA, "secrets.json")
os.environ["EIKO_SECRETS_FILE"] = TEST_SECRETS

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import deep_links
import eiko
import learning
import performance
import phone
import planner
import secrets_store

PASSED = 0


def ok(name, detail=""):
    global PASSED
    PASSED += 1
    print("✓ {}: {}".format(name, detail))


# ١) الميزة 1 — parse_env: أسطر KEY=VALUE بتعليقات واقتباسات
_env = eiko.parse_env("# تعليق\nEIKO_TOKEN=abc123\nEIKO_HOST=127.0.0.1\nEMPTY=\nX=\"quoted\"")
assert _env["EIKO_TOKEN"] == "abc123" and _env["EIKO_HOST"] == "127.0.0.1"
assert _env["EMPTY"] == "" and _env["X"] == "quoted", _env
assert eiko.parse_env("") == {} and eiko.parse_env(None) == {}
ok("parse_env يقرأ .env بسلام (الميزة 1)", "تعليقات + اقتباسات + مفاتيح فارغة")

# ٢) الميزة 1 — connect_from_env: يخزن الرمز ويتحقق (هاتف مزيف)
_env_dir = os.path.join(TEST_DATA, "env_test")
os.makedirs(_env_dir, exist_ok=True)
_env_path = os.path.join(_env_dir, ".env")
with open(_env_path, "w", encoding="utf-8") as f:
    f.write("EIKO_TOKEN=env_token_123\n")
_orig_ping = phone.ping
phone.ping = lambda: {"ok": True, "service": True}
assert eiko.connect_from_env(_env_path) is True
assert secrets_store.get_control_token() == "env_token_123"
phone.ping = lambda: {"ok": False, "auth_required": True, "error": "401"}
assert eiko.connect_from_env(_env_path) is False
phone.ping = _orig_ping
# بلا ملف → False بهدوء لا استثناء
assert eiko.connect_from_env(os.path.join(TEST_DATA, "nope.env")) is False
ok("connect_from_env يقرأ EIKO_TOKEN ويتحقق (الميزة 1)",
   "نجاح = تخزين + تحقق، والفشل رسالة واضحة")

# ٣) الميزة 2 — صيغ الروابط العميقة النقية
assert deep_links.parse_call("اتصل على أحمد") == "أحمد"
assert deep_links.parse_call("كلم خالد") == "خالد"
assert deep_links.parse_call("اتصل على 0612345678") == "0612345678"
assert deep_links.parse_call("كلم أحمد على واتساب") is None  # ليس أمر اتصال هاتفي
assert deep_links.parse_whatsapp("أرسل واتساب لـ أحمد: كيف حالك") == ("أحمد", "كيف حالك")
assert deep_links.parse_whatsapp("ارسل واتساب لاحمد: مرحبا") == ("احمد", "مرحبا")
assert deep_links.parse_sms("أرسل رسالة لـ أحمد: مرحبا") == ("أحمد", "مرحبا")
assert deep_links.parse_share("شارك هذا النص") == "هذا النص"
assert deep_links.parse("اضغط تسجيل الدخول") is None
assert deep_links.parse("") is None and deep_links.parse(None) is None
_p3 = deep_links.parse("افتح youtube.com")
assert _p3 and _p3["kind"] == "open_url", _p3
ok("صيغ الروابط العميقة (الميزة 2)",
   "اتصل/كلم/واتساب/رسالة/مشاركة/رابط + استبعاد واتساب من الاتصال")

# ٤) الميزة 2 — الأرقام والروابط: أرقام عربية وأقواس وترميز عربي للنص
assert deep_links.is_digits("0612345678") and deep_links.is_digits("٠٦١٢٣٤٥٦")
assert deep_links.is_digits("+966 50 123 4567")
assert not deep_links.is_digits("أحمد")
import urllib.parse as _up
_url4 = deep_links.build_wa_url("٠٦-٥٠-١٢٣٤٥٦٧", "مرحبا كيف حالك")
assert _url4 == "https://wa.me/06501234567?text=" + _up.quote("مرحبا كيف حالك"), _url4
assert deep_links.build_smsto_uri("+966501234567") == "smsto:+966501234567"
ok("بناء الروابط: أرقام عربية → موحدة والنص العربي مرمّز (الميزة 2)",
   "wa.me/06501234567?text=%D9%85%D8%B1…")

# ٥) الميزة 2 — حل الأسامي: إصابة/خطأ/التباس (بلا تخمين)
_cs5 = [{"name": "أحمد", "number": "0612345678"}, {"name": "خالد", "number": "065"}]
_hit, _why = deep_links.resolve_contact("احمد", _cs5)
assert _hit and _hit["name"] == "أحمد" and _why is None
_miss, _why2 = deep_links.resolve_contact("سالم", _cs5)
assert _miss is None and "لم أجد" in _why2
_amb, _why3 = deep_links.resolve_contact(
    "خالد", [{"name": "خالد محمد", "number": "1"}, {"name": "خالد يوسف", "number": "2"}])
assert _amb is None and "ملتبس" in _why3
ok("حل جهات الاتصال: إصابة/سؤال بلا تخمين (الميزة 2)", "فشل صريح بديل التخمين")


# ٦) الميزة 2 — التنفيذ عبر هاتف مزيف: الأفعال تمر بالرمز عبر /action
class _FakeDeepPhone(object):
    def __init__(self):
        self.calls = []

    def contacts(self, query="", limit=50, **kw):
        return [{"name": "أحمد", "number": "0612345678"}]

    def do(self, action, args=None):
        self.calls.append((action, args))
        return {"ok": True, "detail": "تم " + action}


_fdp = _FakeDeepPhone()
_r6 = deep_links.execute_call("أحمد", phone_mod=_fdp)
assert _r6["ok"] and _fdp.calls == [("call", {"number": "0612345678"})], _fdp.calls
_r6b = deep_links.execute_whatsapp("أحمد", "كيف حالك", phone_mod=_fdp)
assert _fdp.calls[-1][0] == "open_url" and "wa.me/0612345678" in _fdp.calls[-1][1]["url"]
assert "text=" in _fdp.calls[-1][1]["url"]
_r6c = deep_links.execute_sms("أحمد", "مرحبا", phone_mod=_fdp)
assert _fdp.calls[-1] == ("sms", {"number": "0612345678", "message": "مرحبا"})
_r6d = deep_links.execute_share("مرحبا بالعالم", phone_mod=_fdp)
assert _fdp.calls[-1] == ("share_text", {"text": "مرحبا بالعالم"})
# رقم مباشر بلا بحث جهات
deep_links.execute_call("0650000000", phone_mod=_fdp)
assert _fdp.calls[-1] == ("call", {"number": "0650000000"})
ok("تنفيذ الروابط العميقة عبر التطبيق (الميزة 2)",
   "call/open_url/sms/share_text كلها بالرمز من phone.py")

# ٧) الميزة 2/7 — handle: تنفيذ + سجل أداء بالطبقة «رابط» + تخزين مسار للطبقة (أ)
_before_tasks = learning.stats()["total"]
_h7 = deep_links.handle("أرسل واتساب لـ أحمد: كيف حالك", phone=_FakeDeepPhone())
assert _h7["success"] is True and _h7["layer"] == "رابط" and _h7["kind"] == "whatsapp"
assert learning.stats()["total"] == _before_tasks + 1
_match7, _ratio7 = learning.find_similar("أرسل واتساب لـ أحمد: كيف حالك")
assert _match7 is not None and _ratio7 >= 0.85, _ratio7
assert _match7["actions"][0]["action"] == "open_url"
# ليس أمر رابط → None (يسقط للطبقات التالية)
assert deep_links.handle("اضغط تسجيل الدخول", phone=_FakeDeepPhone()) is None
ok("handle طبقة الروابط: تنفيذ + تسجيل + تخزين المسار للطبقة (أ) (الميزة 2/7)",
   "السجل بطبقة «رابط» والمسار الناجح يُعاد لاحقاً من الذاكرة")

# ٨) الميزة 6 — الأوامر المركبة: كل الفواصل ثم/بعدين/وبعدها/وبعد
_t8 = "افتح واتساب ثم اضغط على خالد ثم اكتب مرحبا ثم أرسل"
_parts8 = planner._split_steps(_t8)
assert _parts8 == ["افتح واتساب", "اضغط على خالد", "اكتب مرحبا", "أرسل"], _parts8
assert planner._split_steps("افتح الكاميرا وبعدها التقط صورة") == ["افتح الكاميرا", "التقط صورة"]
assert planner._split_steps("افتح الإعدادات وبعد اضغط البلوتوث") == ["افتح الإعدادات", "اضغط البلوتوث"]
assert planner._split_steps("شغل يوتيوب بعدين اضغط بحث") == ["شغل يوتيوب", "اضغط بحث"]
_int8 = planner.parse_steps(_t8)
assert [s["intent"] for s in _int8] == ["open", "click", "type", "press_send"], _int8
_steps8 = planner.plan(_t8, {"ui_tree": [], "ok": True},
                       [{"app": "واتساب", "package": "com.whatsapp"}])
assert [s["action"] for s in _steps8] == \
    ["open_app", "find_and_click", "type", "wa_press_send"]
_valid8, _errs8 = planner.validate_plan(_steps8)
assert _valid8, _errs8
ok("الأوامر المركبة بالفواصل الأربعة + «أرسل» = زر الإرسال (الميزة 6)",
   "«افتح واتساب ثم اضغط خالد ثم اكتب مرحبا ثم أرسل» أربع خطوات مرتبة")

# ٩) الميزة 2/4 — كشف النوايا الجديدة في planner
for _t, _want in [
    ("اتصل على أحمد", "call"), ("كلم خالد", "call"),
    ("أرسل رسالة لـ أحمد: مرحبا", "sms_send"),
    ("شارك هذا النص", "share"),
    ("شنو على الشاشة", "screen_context"), ("وين أنا", "screen_context"),
    ("شنو التطبيق المفتوح", "screen_context"), ("أرسل", "press_send"),
]:
    _got = [s["intent"] for s in planner.parse_steps(_t)]
    assert _got and _got[0] == _want, (_t, _got)
# خطة الطبقة (ب) ترفض نوايا الروابط (ينفذها deep_links قبلها)
assert planner.plan("اتصل على أحمد", {"ui_tree": [], "ok": True}, []) is None
ok("كشف نوايا الروابط وسياق الشاشة في planner (الميزة 2/4)",
   "call/sms_send/share/screen_context/press_send + القديم بلا تراجع")

# ١٠) الميزة 4 — جواب «شنو على الشاشة؟» من سياق الشاشة (دالة نقية)
_ctx10 = {
    "ok": True, "app_label": "واتساب", "app": "com.whatsapp",
    "clickable": ["خالد", "محادثات"], "writable": ["رسالة"],
    "visible_text": ["خالد", "محادثات", "أمس"], "count": 33,
}
_ans10 = eiko._screen_context_answer(_ctx10)
assert "واتساب" in _ans10 and "خالد" in _ans10 and "رسالة" in _ans10
assert eiko._screen_context_answer({"ok": False}) == "تعذر قراءة الشاشة الآن."
assert eiko._screen_context_answer(None) == "تعذر قراءة الشاشة الآن."
# get_screen_context من شاشة مزيفة عبر phone.screen
_orig_screen10 = phone.screen
phone.screen = lambda: {
    "ok": True, "active_package": "com.whatsapp", "app_label": "واتساب",
    "ui_tree": [
        {"id": 1, "text": "خالد", "clickable": True},
        {"id": 2, "text": "اكتب رسالة", "editable": True},
        {"id": 3, "text": "عنوان فقط"},
    ], "count": 3}
_gsc10 = eiko.get_screen_context()
assert _gsc10["ok"] and _gsc10["app"] == "com.whatsapp"
assert _gsc10["clickable"] == ["خالد"] and _gsc10["writable"] == ["اكتب رسالة"]
assert set(_gsc10["visible_text"]) == {"خالد", "اكتب رسالة", "عنوان فقط"}
phone.screen = _orig_screen10
ok("جواب سياق الشاشة الكامل (الميزة 4)",
   "التطبيق + الأزرار + حقول الكتابة + النصوص الظاهرة")

# ١١) الميزة 7 — الانعكاسات: تسجيل الفشل واسترجاع الدروس
with learning._conn() as _c11:
    _c11.execute("DELETE FROM reflections")
learning.add_reflection("اتصل على سالم", failure_reason="لم أجد جهة اتصال بهذا الاسم",
                        suggested_fix="قل الاسم الكامل أو الرقم مباشرة")
learning.add_reflection("افتح تويتر", failure_reason="لم تنجح أي طبقة",
                        suggested_fix="علّم المهمة بوضع العرض")
assert learning.reflections_count() == 2
_sugg11 = learning.get_reflection_suggestions("اتصل على سالم")
assert len(_sugg11) == 1 and "لم أجد" in _sugg11[0] and "الاسم الكامل" in _sugg11[0], _sugg11
assert learning.get_reflection_suggestions("افتح انستغرام") == []  # أمر مختلف تماماً
_st11 = learning.stats()
assert _st11.get("reflections") == 2
ok("حلقة الانعكاس: تسجيل واسترجاع دروس الفشل (الميزة 7)",
   "فشل → سبب → إصلاح يُسترجع عند أمر مشابه + --stats يعرضها")

# ١٢) الميزة 2 — طبقة «رابط» موثقة في قاموس الطبقات
assert "رابط" in performance.LAYERS, performance.LAYERS
performance.report(days=7)
ok("طبقة «رابط» في قاموس الطبقات والتقرير (الميزة 2)",
   "كل مسار جديد يُسجَّل بنفس آلية logs/performance.log")

# ١٣) الميزة 5 — واجهة daemon.py CLI: مساعدة بلا فعل جانبي
import daemon
assert hasattr(daemon, "cli_main") and hasattr(daemon, "cli_start")
assert daemon.cli_main([]) == 0  # بلا وسيط → مساعدة فقط
ok("واجهة daemon.py --start/--stop/--status (الميزة 5)",
   "python daemon.py --start يطلق المشرف (قفل إيقاظ + إشعار + إعادة تشغيل)")

print()
print("=" * 48)
print("كل اختبارات الميزات نجحت ({} اختباراً).".format(PASSED))
print("=" * 48)
