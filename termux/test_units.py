# -*- coding: utf-8 -*-
"""
اختبارات وحدات إيكو — تعمل بلا هاتف وبلا إنترنت وبلا نماذج.
التشغيل (داخل مجلد termux):
    python test_units.py
إذا رأيت «كل الاختبارات نجحت» فملفات إيكو سليمة على جهازك.
"""
import json
import http.server
import logging
import os
import signal
import sys
import tempfile
import threading
import time

# مجلد بيانات مؤقت للاختبارات حتى لا نلمس /sdcard ولا بيانات حقيقية
TEST_DATA = tempfile.mkdtemp(prefix="eiko_test_")
os.environ["EIKO_DATA_DIR"] = TEST_DATA
# ملف أسرار مؤقت (الوحدة 0) — لا نلمس ~/eiko/secrets.json الحقيقي
TEST_SECRETS = os.path.join(TEST_DATA, "secrets.json")
os.environ["EIKO_SECRETS_FILE"] = TEST_SECRETS

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import executor
import learning
import matcher
from matcher import normalize
import pattern_detector
import performance
import phone
import planner
import secrets_store
import security
import voice
import brain
import paths
import asr
import app_registry
import daemon
import whatsapp

PASSED = 0


def ok(name, detail=""):
    global PASSED
    PASSED += 1
    print("✓ {}: {}".format(name, detail))


# ١) اختبار تطبيع النص العربي (تشكيل، أ/إ/آ، ة/ه، ى/ي)
n1 = matcher.normalize("إِفتَح الإعدادات العَامّة")
n2 = matcher.normalize("افتح الاعدادات العامه")
assert n1 == n2, "التطبيع مختلف: {!r} vs {!r}".format(n1, n2)
n3 = matcher.normalize("إلى العليا")
n4 = matcher.normalize("الي العليا")
assert n3 == n4
ok("تطبيع النص العربي", n1)

# ٢) الكلمات المفتاحية تتجاهل أفعال الأوامر
kws = matcher.keywords("افتح إنستغرام ثم اضغط تسجيل الدخول")
assert "افتح" not in kws and "اضغط" not in kws, str(kws)
assert "انستغرام" in kws and "تسجيل" in kws, str(kws)
ok("استخراج الكلمات المفتاحية", " ".join(kws))

# ٣) المطابقة التقريبية (fuzzy) — نص متشابه حرفياً ومتشابه بكلمات
assert matcher.similarity("افتح انستغرام", "افتح إنستغرام") > 0.9
assert matcher.similarity("شغل الانستغرام", "افتح انستغرام") >= 0.5  # كلمة واحدة مشتركة
best, score = matcher.find_best("انستغرام", ["واتساب", "إنستغرام", "كاميرا"])
assert best == "إنستغرام" and score > 0.7
ok("المطابقة التقريبية fuzzy", "أفضل مطابقة: {} ({:.0%})".format(best, score))

# ٤) الذاكرة: الحفظ والمطابقة والإحصاءات والموثوقية
learning.DB_PATH = os.path.join(TEST_DATA, "tasks.db")
learning.init()
learning.save(
    "افتح إنستغرام",
    [
        {"action": "open_app", "args": {"app": "com.instagram.android"}},
        {"action": "tap", "args": {"x": 540, "y": 1200}},
        {"action": "wait", "args": {"ms": 1000}},
    ],
    True, "com.instagram.android", (1080, 2400),
)
learning.save("افتح واتساب", [{"action": "open_app", "args": {"app": "com.whatsapp"}}],
              True, "com.whatsapp")

match, ratio = learning.find_similar("افتح انستغرام")  # قريبة جداً
assert match is not None and ratio >= 0.85, "لم تجد مهمة مشابهة ({})".format(ratio)
ok("ذاكرة إيكو: مطابقة مهمة", "«{}» ({:.0%})".format(match["command"], ratio))

match2, ratio2 = learning.find_similar("افتح الإعدادات")
assert match2 is None, "يجب ألا تطابق الإعدادات مع إنستغرام ({})".format(ratio2)
ok("ذاكرة إيكو: لا تطابق خاطئ", "أعلى تشابه {:.0%} دون العتبة".format(ratio2))

# الخطوة المحفوظة tap حُفظت بإحداثيات نسبية (rel)
tap_step = [s for s in match["actions"] if s["action"] == "tap"][0]
assert "rel" in tap_step, "tap بلا إحداثيات نسبية"
assert abs(tap_step["rel"]["rx"] - 0.5) < 0.01
assert abs(tap_step["rel"]["ry"] - 0.5) < 0.01
ok("حفظ الموقع النسبي rel", json.dumps(tap_step["rel"]))

# الإحصاءات وتتبع التشغيل والموثوقية
stats = learning.stats()
assert stats["total"] == 2 and stats["successful"] == 2
learning.record_run(match["id"], True)
learning.record_run(match["id"], True)
# نجاح >95% بعد ≥10 مرات: نكمل 8 محاولات ناجحة إضافية
for _ in range(8):
    learning.record_run(match["id"], True)
assert learning.mark_trusted_if_eligible(match["id"]) is True
m, _r = learning.find_similar("افتح انستغرام")
assert m["trusted"] is True
ok("ترقية المهمة إلى موثوقة (>95% بعد 10 مرات)")

# ٥) محلل القواعد (الطبقة ب): فهم أوامر عربية بلا نموذج
steps = planner.parse_steps("افتح إنستغرام")
assert len(steps) == 1 and steps[0]["intent"] == "open"
assert "انستغرام" in steps[0]["value"] or steps[0]["value"]
steps = planner.parse_steps("اضغط على تسجيل الدخول")
assert steps[0]["intent"] == "click" and "تسجيل" in steps[0]["value"]
steps = planner.parse_steps("اكتب كيف حالك")
assert steps[0]["intent"] == "type" and steps[0]["value"] == "كيف حالك"
steps = planner.parse_steps("مرر لأسفل")
assert steps[0]["intent"] == "scroll"
steps = planner.parse_steps("ارجع")
assert steps[0]["intent"] == "back"
steps = planner.parse_steps("افتح الإعدادات ثم اضغط البلوتوث")
assert len(steps) == 2 and steps[0]["intent"] == "open" and steps[1]["intent"] == "click"
steps = planner.parse_steps("قل لي نكتة عن الحياة")
assert steps == []  # غير مفهوم → الطبقة تعجز بسلام
ok("محلل القواعد (الطبقة ب)", "أمر مركب من خطوتين فُهم صحيحاً")

# خطة تنفيذية مع قائمة تطبيقات وهمية (تسميات كما تظهر على هاتف عربي)
fake_apps = [{"app": "إنستغرام", "package": "com.instagram.android"},
             {"app": "واتساب", "package": "com.whatsapp"}]
fake_screen = {"ok": True, "size": [1080, 2400],
               "ui_tree": [{"id": 1, "text": "تسجيل الدخول", "c": [540, 800], "clickable": True}],
               "nodes": [], "active_package": "x", "activity": "y"}
plan = planner.plan("افتح انستغرام", fake_screen, fake_apps)
assert plan is not None and plan[0]["action"] == "open_app"
assert plan[0]["args"]["app"] == "com.instagram.android"
ok("تخطيط الطبقة ب", "open_app → " + plan[0]["args"]["app"])

# ٦) المنفذ: بحث نصي في الشجرة + fallback الموقع النسبي + التحقق
node = executor.find_node(fake_screen, "تسجيل الدخول")
assert node is not None and node["id"] == 1
node = executor.find_node(fake_screen, "تسجيل دخول")  # بدون «ال»
assert node is not None, "المطابقة الجزئية يجب أن تجد النص"
node = executor.find_node(fake_screen, "شيء غير موجود إطلاقاً")
assert node is None
ok("البحث عن عنصر بالاسم في الشجرة")

# fallback الموقع النسبي: نفس النسبة على شاشة بدقة مختلفة
r_action, r_args = executor.resolve_step(
    {"action": "tap", "args": {"x": 540, "y": 1200},
     "rel": {"rx": 0.5, "ry": 0.5}}, {"size": [720, 1600], "ui_tree": []})
assert r_action == "tap" and r_args["x"] == 360 and r_args["y"] == 800
ok("fallback الموقع النسبي", "540→360 على شاشة 720px")

# التحقق: ظهور نص جديد بعد الخطوة = خطوة ناجحة
before = {"ui_tree": [{"id": 1, "text": "تسجيل الدخول"}]}
after = {"ui_tree": [{"id": 1, "text": "تسجيل الدخول"},
                     {"id": 2, "text": "رقم الهاتف"}]}
assert executor.verify_step(before, after, expect="رقم الهاتف") is True
assert executor.verify_step(before, before) is False  # لا تغيير = غير مُتحقق
ok("التحقق من نجاح الخطوة (بلا صورة)")

# تنفيذ خطوات بخادم وهمي (بدون هاتف)
calls = []
def fake_do(action, args):
    calls.append((action, args))
    return {"ok": True}

def fake_screen_fn():
    return {"size": [1080, 2400],
            "ui_tree": [{"id": 7, "text": "موافق", "c": [540, 900], "clickable": True}]}

ok_run, executed, failures = executor.run_steps(
    [{"action": "find_and_click", "args": {"text": "موافق"}}],
    fake_do, fake_screen_fn, delay_between=0,
)
assert ok_run and executed and executed[0]["action"] == "click_node"
assert calls[0][0] == "click_node"
ok("التنفيذ بالعناصر (find_and_click → click_node)")

# ٧) كاشف الأنماط: تكرار 3 مرات خلال 24 ساعة → اقتراح
pattern_detector.DB_PATH = learning.DB_PATH  # نفس قاعدة الاختبار
sig_actions = [{"action": "open_app", "args": {"app": "com.whatsapp"}}]
assert pattern_detector.observe(sig_actions) is False  # 1
assert pattern_detector.observe(sig_actions) is False  # 2
assert pattern_detector.observe(sig_actions) is True   # 3 → اقترح الحفظ
assert pattern_detector.observe(sig_actions) is False  # 4 → لا تكرر الاقتراح
ok("كاشف الأنماط (تكرار 3 خلال 24 ساعة → اقتراح)")

# بصمة مختلفة بإزاحة نقر صغيرة → نفس البصمة (شبكة 48px)
a = [{"action": "tap", "args": {"x": 540, "y": 1200}}]
b = [{"action": "tap", "args": {"x": 552, "y": 1212}}]
assert pattern_detector._signature(a) == pattern_detector._signature(b)
ok("بصمة التسلسل تتسامح مع انزياح النقر")

# ٨) سجل الأداء + التقرير
performance.PERF_LOG = os.path.join(TEST_DATA, "performance.log")
performance.log_run("افتح واتساب", "أ", 45, True, 2, "موثوقة")
performance.log_run("اضغط موافق", "ب", 180, True, 1)
performance.log_run("أمر صعب", "-", 3200, False, 0, "لم تنجح أي طبقة")
rep = performance.report(days=7)
assert rep["total"] == 3
assert rep["per_layer"]["أ"]["count"] == 1
assert 0 < rep["under_300ms"] < 100
assert rep["under_2000ms"] > 60
ok("سجل الأداء والتقرير", "3 مهام: 67% تحت 300ms")

# ٩) الأمان: التأكيد والرفض والتطبيقات المحمية
decision, reason = security.check_command("احذف المحادثات القديمة")
assert decision == "ask", "يجب طلب تأكيد لأمر فيه حذف: {}".format(reason)
decision2, _ = security.check_command("افتح إنستغرام")
assert decision2 == "allow"
decision3, reason3 = security.check_command("فرمت الهاتف")
assert decision3 == "deny", "يجب رفض أمر الفرمت"
# التطبيقات المحروسة (بنوك/محافظ) — M4: تأكيد صوتي إلزامي للفتح (لا رفض قاطعاً)
security.CONFIG["protected_apps"] = ["com.bank.app"]
d4, _ = security.check_action("open_app", {"app": "com.bank.app"})
assert d4 == "ask", "التطبيق المحروس يجب أن يطلب تأكيداً إلزامياً: {}".format(d4)
d5, _ = security.check_action("open_app", {"app": "com.whatsapp"})
assert d5 == "allow"
ok("الأمان: تأكيد + رفض + تطبيقات محمية")

# ١٠) كلمة التنبيه «يا إيكو» (الخطوة 7)
cmd = voice.extract_command("يا إيكو افتح واتساب")
assert cmd == "افتح واتساب", "النتيجة: {!r}".format(cmd)
cmd2 = voice.extract_command("إيكو افتح واتساب")
assert cmd2 == "افتح واتساب"
cmd3 = voice.extract_command("افتح واتساب من دون نداء")
assert cmd3 is None, "بلا نداء يجب أن يرجع None"
ok("كلمة التنبيه يا إيكو", cmd)

# ١١) تنظيف رد النموذج (للطبقات ج/د/هـ)
d1 = brain._clean_json_text(
    '```json\n{"action": "tap", "args": {"x": 540, "y": 1200}, "reason": "زر تسجيل الدخول"}\n```'
)
obj = json.loads(d1)
assert obj["action"] == "tap"
ok("تنظيف رد النموذج")

# ١٢) مسارات التدريب (الخطوة 3) — بلا هاتف
from training import trajectory_db, failure_learner
trajectory_db.DB_PATH = os.path.join(TEST_DATA, "trajectories.db")
trajectory_db.init()
tid = trajectory_db.save_trajectory(
    "فتح واتساب",
    [{"action": "open_app", "args": {"app": "com.whatsapp"}}],
    source="demo",
)
assert trajectory_db.find_by_name("فتح واتساب") is not None
trajs = trajectory_db.list_trajectories()
assert trajs[0]["task_name"] == "فتح واتساب"
# متعلم الإخفاق: 3 إخفاقات → اقتراح التعليم
assert failure_learner.record_failure("مهمة صعبة") is False
assert failure_learner.record_failure("مهمة صعبة") is False
assert failure_learner.record_failure("مهمة صعبة") is True
failure_learner.reset("مهمة صعبة")
assert failure_learner.failure_count("مهمة صعبة") == 0
ok("قاعدة المسارات + متعلم الإخفاق (3 إخفاقات → تعليم)")

# ١٣) مسارات بيانات إيكو في مجلد الاختبار (لا /sdcard أثناء الاختبار)
assert paths.DATA_DIR == TEST_DATA
ok("مجلد البيانات قابل للتوجيه (اختبار بلا هاتف)")

# ١٤) الوحدة 0 — ملف الأسرار خارج git: كتابة وقراءة رمز الإقران
assert secrets_store.path() == TEST_SECRETS, secrets_store.path()
secrets_store.set_key("control_token", "abc123")
assert secrets_store.get("control_token") == "abc123"
assert secrets_store.get("missing", "افتراض") == "افتراض"
# كتابة سر ثانٍ لا تمحو الأول — الأسرار تعيش في ملف واحد
secrets_store.set_key("another_key", "v2")
assert secrets_store.get("control_token") == "abc123" and secrets_store.get("another_key") == "v2"
with open(TEST_SECRETS, "r", encoding="utf-8") as f:
    assert "abc123" in f.read()  # الملف قابل للقراءة نصاً (JSON)
ok("ملف الأسرار secrets.json", secrets_store.path())

# ١٥) الوحدة 0 — بوابة المصادقة: رفض 401 بلا رمز/برمز خطأ، وقبول بالرمز الصحيح
# خادم محلي وهمي يحاكي سلوك تطبيق إيكو: كل طلب بلا ترويسة X-Eiko-Token → 401
_EXPECTED = "tok_unit0_9f1c"

class _AuthHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.headers.get("X-Eiko-Token") == _EXPECTED:
            body, code = json.dumps({"ok": True, "service": True}).encode(), 200
        else:
            body, code = json.dumps({"ok": False, "error": "unauthorized"}).encode(), 401
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # نكتم سجل الخادم الوهمي

_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _AuthHandler)
threading.Thread(target=_srv.serve_forever, daemon=True).start()
_old_base, phone.BASE = phone.BASE, "http://127.0.0.1:%d" % _srv.server_address[1]
try:
    # بلا رمز → رفض مع تعليم auth_required (يجب على الوكيل طلب الإقران)
    secrets_store.set_key("control_token", "")
    r1 = phone.ping()
    assert r1.get("auth_required") is True and not r1.get("ok"), str(r1)
    # رمز خطأ → رفض أيضاً
    secrets_store.set_key("control_token", "wrong-token-xyz")
    r2 = phone.ping()
    assert r2.get("auth_required") is True, str(r2)
    # الرمز الصحيح → قبول
    secrets_store.set_key("control_token", _EXPECTED)
    r3 = phone.ping()
    assert r3.get("ok") is True, str(r3)
    # الترويسة تُبنى فعلاً من ملف الأسرار
    h = phone.auth_headers()
    assert h.get("X-Eiko-Token") == _EXPECTED, str(h)
    # طلب POST بلا جسم صحيح لا ينفذ — لكن الترويسة تُرسل في POST أيضاً
    # (اختبار النص الكامل في الخادم الوهمي عبر /ping يكفي للبوابة)
finally:
    phone.BASE = _old_base
    _srv.shutdown()
ok("بوابة المصادقة 401/200", "رفض بلا رمز وبرمز خطأ + قبول بالرمز الصحيح")

# ١٦) الوحدة 0 — قائمة التأكيد الموسعة: كل الأفعال الحساسة عربية وإنجليزية
_required = [
    # عربية (بكلا الشكلين المُشَكّل يغني التجريد في المطابقة)
    "ارسال", "إرسال", "ابعث", "ابعت", "ارسل", "اتصل", "كلم",
    "حول", "تحويل", "ادفع", "دفع", "شراء", "احذف", "حذف",
    # إنجليزية (الأوامر المختلطة)
    "send", "text", "message", "call", "dial",
    "pay", "buy", "transfer", "delete", "remove",
]
_missing = [w for w in _required if w not in security.CONFIG["confirm_words"]]
assert not _missing, "كلمات ناقصة من confirm_words: {}".format(_missing)
ok("قائمة التأكيد الموسعة", "{} كلمة حساسة عربية وإنجليزية".format(len(security.CONFIG["confirm_words"])))

# ١٧) الوحدة 0 — الأوامر الإنجليزية والمُشَكّلة تكتشفها الفحوصات
for eng_cmd in ("send a message to mom", "call dad", "transfer 100 dollars", "delete the file"):
    d, _ = security.check_command(eng_cmd)
    assert d == "ask", eng_cmd
d_open, _ = security.check_command("open the camera")
assert d_open == "allow", "أمر عادي بلا كلمات حساسة يجب أن يُسمح"
# نص مُشَكّل بالتشكيل يُكتشف رغم الحركات
for voc_cmd in ("اِحْذَف الرسائل", "اِحْذِف", "اَدْفَع", "اِتَّصِلْ بِخالِد"):
    dv, _ = security.check_command(voc_cmd)
    assert dv == "ask", voc_cmd
ok("الأوامر الإنجليزية والمُشَكّلة تطلب تأكيداً", "send/call/transfer/delete + حذف/ادفع/اتصل مُشَكّلة")

# ١٨) M1 — بناء وسائط لغة محرك termux: -l عند الدعم + التثبيت اليدوي أولوية
assert asr.build_language_args("ar", True) == ["-l", "ar"]
assert asr.build_language_args("ar-SA", True) == ["-l", "ar-SA"]
assert asr.build_language_args("ar", False) == []            # لا دعم → بلا وسيطة
assert asr.build_language_args(None, True) == []            # بلا لغة → بلا وسيطة
assert asr.build_language_args("ar", False, pinned=["-l", "ar-EG"]) == ["-l", "ar-EG"]
assert asr.build_language_args(None, False, pinned=None) == []
ok("توجيه لغة محرك termux (M1)", "-l عند الدعم + تثبيت يدوي أولوية")

# ١٩) M1 — تهدئة حلقة الاستماع المتزايدة (وقف وميض الميكروفون)
assert asr.next_backoff(0) == 0.0                 # كلام مسموع = لا انتظار
b1, b2, b5, b9 = (asr.next_backoff(k) for k in (1, 2, 5, 9))
assert 0 < b1 <= b2 <= b5 <= b9                   # تزايد لطيف
assert asr.next_backoff(50) == asr.ASR_DEFAULTS["cooldown_max_s"]  # سقف
assert asr.next_backoff(100, base=2.0, cap=8.0) == 8.0              # سقف مخصص
ok("تهدئة الاستماع المتزايدة (M1)", "سقف {}s مهما طال الفراغ".format(asr.ASR_DEFAULTS["cooldown_max_s"]))

# ٢٠) M1 — اختيار المحرك من نتائج القياس: الدقة أولاً ثم الزمن
_r = {
    "termux": {"n": 5, "accuracy": 0.6, "latency_ms": 3000},
    "whisper": {"n": 5, "accuracy": 0.9, "latency_ms": 9000},
    "vosk": {"n": 5, "accuracy": 0.9, "latency_ms": 4000},
}
assert asr.pick_best(_r) == "vosk"                 # تعادل دقة → الأسرع
assert asr.pick_best({}) is None                   # لا نتائج → لا توصية
assert asr.pick_best({"x": {"n": 0, "accuracy": 1.0}}) is None      # بلا عبارات
assert asr.pick_best({"x": "ليس قاموساً"}) is None
ok("اختيار المحرك بالقياس (M1)", "دقة متساوية → الأسرع يفوز")

# ٢١) M1 — قراءة مخرجات whisper.cpp + درجة التشابه المعطّل
_w = asr.parse_whisper_output(
    "whisper_init: model loaded\n"
    "[00:00:00.000 --> 00:00:02.000] افتح الكاميرا\n"
    "[00:00:02.000 --> 00:00:04.000] now please\n"
    "\n"
)
assert _w == "افتح الكاميرا now please", repr(_w)
assert asr.parse_whisper_output("") == ""
assert asr.score("افتح الكاميرا", "افتح الكاميره") > 0.7   # تطبيع ة/ه
assert asr.score("", "شيء") == 0.0
assert asr.score("نص", "") == 0.0
ok("قراءة مخرجات whisper + درجة التشابه (M1)", _w)

# ٢٢) M1 — إعدادات asr مدموجة من الافتراضيات حتى لو غاب مفتاح المستخدم
_asr_cfg = asr.asr_config()
assert _asr_cfg["engine"] == "termux" and _asr_cfg["language"] == "ar"
assert security.CONFIG["asr"]["engine"] == "termux"          # موجود في CONFIG الأصلية
ok("إعدادات محركات الصوت مدموجة (M1)", "engine=termux language=ar")

# ٢٣) M2 — ملف حالة الوكيل الدائم: كتابة ودمج وقراءة
daemon.STATUS_PATH = os.path.join(TEST_DATA, "daemon_status.json")
daemon.write_status(running=True, pid=4242)
daemon.write_status(battery_pct=77)
_st = daemon.read_status()
assert _st["running"] is True and _st["pid"] == 4242 and _st["battery_pct"] == 77
assert daemon.read_status()  # موجود (دمج لا يمحو)
ok("ملف حالة الوكيل الدائم (M2)", "كتابة ← دمج ← قراءة")

# ٢٤) M2 — قراءة البطارية وحد كتم الصوت
assert daemon.parse_battery('{"percentage": 42}') == 42
assert daemon.parse_battery('{"percentage": 15.0}') == 15
assert daemon.parse_battery('{"percentage": 9}') == 9
assert daemon.parse_battery('{"other": 1}') is None
assert daemon.parse_battery('ليس json') is None
assert daemon.voice_paused(14) is True
assert daemon.voice_paused(15) is False
assert daemon.voice_paused(None) is False and daemon.voice_paused(100) is False
ok("البطارية وحد الكتم (M2)", "كتم تحت 15% فقط")

# ٢٥) M2 — تهدئة إعادة تشغيل المشرف (بلا دوران انهيار)
assert daemon.restart_delay(5, 0) == 10            # انهيار فوري → ضاعف
assert daemon.restart_delay(1800, 0) == 3600        # السقف
assert daemon.restart_delay(5000, 0) == 3600       # لا يتجاوز السقف
assert daemon.restart_delay(5, 200) == 5            # تشغيل سليم ≥120s → إعادة ضبط
assert daemon.restart_delay(1800, 200) == 5
ok("تهدئة إعادة تشغيل المشرف (M2)", "5s → ساعة ثم إعادة ضبط")

# ٢٦) M2 — بوابة رمز الإقران لنقطة نهاية الأوامر (401/200) + استلام الأمر
import urllib.request
import urllib.error
secrets_store.set_key("control_token", "daemon_unit0_token")
_got = []
_dsrv = daemon.make_server(lambda t: _got.append(t), port=0)
threading.Thread(target=_dsrv.serve_forever, daemon=True).start()
_dbase = "http://127.0.0.1:%d" % _dsrv.server_address[1]

def _post(url, data, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["X-Eiko-Token"] = token
    req = urllib.request.Request(url, data=json.dumps(data).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code

assert _post(_dbase + "/wake-command", {"text": "افتح الكاميرا"}) == 401       # بلا رمز
assert _post(_dbase + "/wake-command", {"text": "افتح الكاميرا"}, token="WRONG") == 401
assert _post(_dbase + "/wake-command", {"text": "افتح الكاميرا", "await": True},
             token="daemon_unit0_token") == 200
assert _got == ["افتح الكاميرا"]                                          # استُلم ونُفذ (await=true)
assert _post(_dbase + "/wake-command", {"text": ""},
             token="daemon_unit0_token") == 400                          # نص فارغ مرفوض
_dsrv.stop()
ok("بوابة الأوامر 401/200 + الاستلام (M2)", "POST /wake-command برمز الإقران فقط")

# ٢٧) M3 — تفريغ ملف صوتي بأول محرك ملفات متاح (محركات وهمية — termux يُتخطى)
class _FakeFileEngine(object):
    name = "fakevosk"
    def available(self):
        return True, ""
    def transcribe_file(self, wav_path, language=None):
        return "افتح الكاميرا"

class _FakeBrokenEngine(object):
    name = "fakebroken"
    def available(self):
        return True, ""
    def transcribe_file(self, wav_path, language=None):
        raise RuntimeError("انهيار متعمد")

class _FakeUnavailableEngine(object):
    name = "fakenotready"
    def available(self):
        return False, "غير متاح"

_old_engines = asr._ENGINES
asr._ENGINES = (_FakeUnavailableEngine, _FakeBrokenEngine, _FakeFileEngine)
try:
    # الترتيب: غير المتاح يُتخطى، المتعطل يُتجاوز بأمان، الأول الناجح يفوز
    text, engine = asr.transcribe_file("/وهم.wav")
    assert text == "افتح الكاميرا" and engine == "fakevosk", (text, engine)
finally:
    asr._ENGINES = _old_engines
ok("تفريغ ملف صوت بأول محرك متاح (M3)", "غير المتاح والمتعطل يُتخطيان بأمان")

# ٢٨) M3 — استلام أمر صوتي في نقطة نهاية الوكيل (بلا نص → فك الصوت وتنفيذه)
import base64 as _b64mod
import wave as _wavmod
_wav_path = os.path.join(TEST_DATA, "cmd_in.wav")
with _wavmod.open(_wav_path, "wb") as _w:
    _w.setnchannels(1)
    _w.setsampwidth(2)
    _w.setframerate(16000)
    _w.writeframes(b"\x00\x00" * 8000)   # ثانية صمت
with open(_wav_path, "rb") as f:
    _audio_b64 = _b64mod.b64encode(f.read()).decode("ascii")

_orig_tf = asr.transcribe_file
asr.transcribe_file = lambda p, language=None: ("افتح الكاميرا", "fakevosk")
try:
    _got2 = []
    _srv2 = daemon.make_server(lambda t: _got2.append(t), port=0)
    threading.Thread(target=_srv2.serve_forever, daemon=True).start()
    _base2 = "http://127.0.0.1:%d" % _srv2.server_address[1]
    # بلا نص لكن مع صوت → يُفك ويُستلم
    assert _post(_base2 + "/wake-command", {"audio_base64_wav": _audio_b64, "await": True},
                 token="daemon_unit0_token") == 200
    assert _got2 == ["افتح الكاميرا"], _got2
    # لا نص ولا صوت → رفض (مخطط ناقص)
    assert _post(_base2 + "/wake-command", {}, token="daemon_unit0_token") == 400
    # النص إن وُجد يُقدَّم على الصوت (أسرع)
    assert _post(_base2 + "/wake-command", {"text": "افتح واتساب", "audio_base64_wav": _audio_b64,
                                            "await": True},
                 token="daemon_unit0_token") == 200
    assert _got2[-1] == "افتح واتساب"
    _srv2.stop()
finally:
    asr.transcribe_file = _orig_tf
ok("أمر صوتي عبر POST /wake-command (M3)", "فُك الصوت ونُفذ كنص + النص له الأولوية")

# ٢٩) M4 — التصنيف التلقائي للتطبيقات (بنوك=محروس، رسائل، وسائط، إعدادات...)
assert app_registry.categorize("com.whatsapp", "واتساب") == "messaging"
assert app_registry.categorize("com.android.settings", "الإعدادات") == "settings"
assert app_registry.categorize("com.abc.bank.app", "أي شيء") == "banking"
assert app_registry.categorize("com.sec.android.app.camera", "الكاميرا") == "media"
assert app_registry.categorize("com.unknown.thing", "غريب") == "other"
assert app_registry.is_protected_category("banking") is True
assert app_registry.is_protected_category("media") is False
ok("التصنيف التلقائي للتطبيقات (M4)", "بنك/محفظة = محروس تلقائياً")

# ٣٠) M4 — السجل: تحديث + تغيّر إصدار → مسارات «تحتاج مراجعة» (لا حذف) + إثراء
app_registry.DB_PATH = os.path.join(TEST_DATA, "apps.db")
app_registry.init()
_apps_in = [
    {"app": "واتساب", "package": "com.whatsapp", "vc": 10},
    {"app": "Instagram", "package": "com.instagram.android", "vc": 200},
]
_st = app_registry.refresh(_apps_in, force=True)
assert _st["total"] == 2 and _st["version_changed"] == 0
_tid = trajectory_db.save_trajectory(
    "فتح واتساب",
    [{"action": "open_app", "args": {"app": "com.whatsapp"}}],
    source="demo")
_st2 = app_registry.refresh(
    [{"app": "واتساب", "package": "com.whatsapp", "vc": 11}], force=True)
assert _st2["version_changed"] == 1, _st2
_trajs = trajectory_db.list_trajectories()
_row = [t for t in _trajs if t["id"] == _tid][0]
assert _row["needs_review"] is True, "تحديث واتساب يجب أن يعلّم مساره للمراجعة"
_enriched = app_registry.enrich(_apps_in)
assert any(a.get("app") == "انستا" and a.get("package") == "com.instagram.android"
           for a in _enriched), "الإثراء يضيف الأسماء البديلة من config"
ok("سجل التطبيقات (M4)", "إصدار جديد → مسار تحتاج مراجعة + إثراء الأسماء البديلة")

# ٣١) M4 — مطابقة اسم التطبيق وكشف الغموض (تطابقان متقاربان → اسأل)
_pkg, _sc = app_registry.resolve("واتساب", _apps_in)
assert _pkg == "com.whatsapp" and _sc >= 0.45
_pkg_none, _empty = app_registry.resolve("شيء غير موجود إطلاقاً", _apps_in)
assert _pkg_none is None and _empty == []
_two = [{"app": "Chrome", "package": "com.android.chrome"},
        {"app": "Chromex", "package": "com.chromex.app"}]
_pkg_amb, _cands = app_registry.resolve("chrom", _two)
assert _pkg_amb is None and len(_cands) == 2, (_pkg_amb, _cands)
ok("مطابقة التطبيق + كشف الغموض (M4)", "تطابقان متقاربان → سؤال «أيهما تقصد؟»")

# ٣٢) M4 — قدرات الواجهة من شجرة العناصر (بحث/إدخال/قوائم/إرسال/WebView)
_caps = app_registry.analyze_capabilities({
    "ui_tree": [
        {"cls": "EditText", "res": "search_bar", "editable": True},
        {"cls": "RecyclerView"},
        {"cls": "Button", "text": "إرسال", "clickable": True},
        {"cls": "WebView"},
        {"cls": "ImageView"},
    ]})
assert _caps["search_field"] is True
assert _caps["input_fields"] == 1
assert _caps["lists"] == 1
assert _caps["send_buttons"] == 1
assert _caps["webview"] is True and _caps["canvas"] is False
app_registry.record_capabilities("com.whatsapp", {"ok": True, "ui_tree": []})
assert app_registry.get_capabilities("com.whatsapp")["input_fields"] == 0
ok("قدرات الواجهة من الشجرة (M4)", "بحث/إدخال/قائمة/إرسال/WebView")

# ٣٣) M4 — الحماية داخل التطبيقات المحروسة: لا لقطات ولا كتابة
security.CONFIG["protected_apps"] = ["com.bank.app"]
_d_open, _ = security.check_action("open_app", {"app": "com.bank.app"})
assert _d_open == "ask"
_d_shot, _ = security.check_action("screenshot", {}, active_package="com.bank.app")
assert _d_shot == "deny"
_d_type, _ = security.check_action("type", {"text": "سلام"}, active_package="com.bank.app")
assert _d_type == "deny"
_d_tap, _ = security.check_action("tap", {"x": 1, "y": 2}, active_package="com.bank.app")
assert _d_tap == "allow"
_d_free, _ = security.check_action("type", {"text": "سلام"}, active_package="com.whatsapp")
assert _d_free == "allow" or _d_free == "ask"  # خارج المحروس: القواعد العامة فقط
ok("الحماية داخل التطبيقات المحروسة (M4)", "لا لقطات ولا كتابة داخل بنك/محفظة")

# ٣٤) M5 — التطبيع يوحّد الأرقام العربية والترقيم (ئ→ي قاعدة قائمة)
assert normalize("٥ دقائق و ٣ مرات") == "5 دقايق و 3 مرات"
assert normalize("مرحبا؟ جيد، تمام؛") == "مرحبا? جيد, تمام;"
assert normalize("٩٩٪") == "99%"
ok("تطبيع الأرقام والترقيم (M5)", "٠-٩ → 0-9 و ؟،؛ → Latin")

# ٣٥) M5 — أوامر إنجليزية بالكامل (خريطة الأفعال الثنائية)
steps = planner.parse_steps("open youtube")
assert steps and steps[0]["intent"] == "open" and steps[0]["value"] == "youtube", steps
steps = planner.parse_steps("click subscribe")
assert steps[0]["intent"] == "click" and steps[0]["value"] == "subscribe", steps
steps = planner.parse_steps("type hello world")
assert steps[0]["intent"] == "type" and steps[0]["value"] == "hello world", steps
steps = planner.parse_steps("scroll down")
assert steps[0]["intent"] == "scroll", steps
steps = planner.parse_steps("go back")
assert steps[0]["intent"] == "back", steps
steps = planner.parse_steps("Open YouTube")   # حالة أحرف مختلفة
assert steps[0]["intent"] == "open" and steps[0]["value"] == "YouTube", steps
ok("الأوامر الإنجليزية (M5)", "open/click/type/scroll/back")

# ٣٦) M5 — أوامر مزيج عربي/إنجليزي في نفس الجملة
steps = planner.parse_steps("افتح youtube ثم اضغط subscribe")
assert len(steps) == 2 and steps[0]["intent"] == "open" and steps[0]["value"] == "youtube", steps
assert steps[1]["intent"] == "click" and steps[1]["value"] == "subscribe", steps
steps = planner.parse_steps("open واتساب then click خالد")
assert len(steps) == 2 and steps[0]["value"] == "واتساب" and steps[1]["value"] == "خالد", steps
ok("الأوامر المختلطة عربي/إنجليزي (M5)", "فعل عربي + اسم لاتيني و العكس")

# ٣٧) M6 — التحقق من الخطة قبل التنفيذ (JSON مهيكل صالح قبل أي إجراء)
_good = [
    {"action": "open_app", "args": {"app": "com.whatsapp"}},
    {"action": "find_and_click", "args": {"text": "خالد"}},
    {"action": "type", "args": {"text": "كيف حالك"}},
]
v, errs = planner.validate_plan(_good)
assert v, errs
_bad = [
    {"action": "kill_everything", "args": {}},   # إجراء غير معروف
    {"action": "tap", "args": {"x": 1}},          # tap بلا y
    {"action": "type", "args": {}},                # type بلا text
]
v2, errs2 = planner.validate_plan(_bad)
assert not v2 and len(errs2) >= 3, errs2
v3, errs3 = planner.validate_plan([{"action": "back", "args": {}}] * (planner.MAX_SUBTASKS + 1))
assert not v3
v4, errs4 = planner.validate_plan([])
assert not v4 and errs4 == ["خطة فارغة"]
ok("التحقق من الخطة قبل التنفيذ (M6)", "إجراء معروف + وسائط كاملة + سقف المهام الفرعية")

# ٣٨) M6 — التوضيح عند نقص المعطيات (بلا هاتف)
assert planner.clarify("ارسل رسالة") is not None
assert "من" in planner.clarify("ارسل رسالة")
assert planner.clarify("ارسل رسالة الى خالد") is None
assert planner.clarify("send a message to mom") is None
assert planner.clarify("اتصل") is not None
assert planner.clarify("اتصل بخالد") is None
assert planner.clarify("كلم خالد") is None
assert planner.clarify("افتح واتساب") is None
ok("التوضيح عند نقص المعطيات (M6)", "رسالة بلا مستلم → «إلى من؟» + مكالمة بلا طرف → «بمن؟»")

# ٣٩) M7A — إلغاء الأمر: عبارات الإلغاء + دورة الإشارة (لمس/فحص/مسح)
import cancel as cancel_mod
assert cancel_mod.is_cancel_text("ألغ الأمر") is True
assert cancel_mod.is_cancel_text("أوقف الأمر من فضلك") is True
assert cancel_mod.is_cancel_text("cancel the task") is True
assert cancel_mod.is_cancel_text("افتح واتساب") is False
assert cancel_mod.requested() is False
cancel_mod.touch()
assert cancel_mod.requested() is True
cancel_mod.clear()
assert cancel_mod.requested() is False
ok("إلغاء الأمر بطلبه أو بالإشارة (M7A)", "«ألغ الأمر»/cancel + ملف إشارة يُفحص كل خطوة")

# ٤٠) M7B — أسماء المستخدم البديلة (مع اتصال حروف الجر مثل «لأمي»)
import context as context_mod
_r1 = context_mod.resolve_aliases("ارسل رسالة لأمي", {"أمي": "0501234567"})
assert "0501234567" in _r1 and "لأمي" not in _r1, _r1
_r2 = context_mod.resolve_aliases("اتصل بأمي", {"أمي": "0501234567"})
assert "0501234567" in _r2, _r2
_r3 = context_mod.resolve_aliases("افتح واتساب", {"أمي": "0501234567"})
assert _r3 == "افتح واتساب"                       # لا تغيير بلا الاسم
_r4 = context_mod.resolve_aliases("ارسل رسالة لأمي", {})
assert _r4 == "ارسل رسالة لأمي"                   # بلا أسماء → النص كما هو
_r5 = context_mod.resolve_aliases("كلم امي الحين", {"امي": "050"})
assert "050" in _r5 and "امي" not in _r5.split(), _r5
ok("أسماء المستخدم البديلة (M7B)", "«لأمي» → «لـ0501234567» مع حفظ حرف الجر")

# ٤١) M7B — سياق آخر ٥ أوامر + نسب نجاح الأوامر داخل التطبيقات
context_mod.RECENT_PATH = os.path.join(TEST_DATA, "context.json")
context_mod.APP_STATS_PATH = os.path.join(TEST_DATA, "app_stats.json")
context_mod.clear()
for i in range(7):
    context_mod.record_command("أمر {}".format(i))
_recent = context_mod.recent()
assert len(_recent) == context_mod.MAX_RECENT == 5, len(_recent)
assert _recent[-1]["text"] == "أمر 6"                     # الأحدث فقط (بلا القدمى)
context_mod.finish_command("أمر 6", "تم", True)
_last = context_mod.recent()[-1]
assert _last["success"] is True and _last["summary"] == "تم"
context_mod.record_app_run("com.whatsapp", True)
context_mod.record_app_run("com.whatsapp", False)
assert context_mod.app_success_rate("com.whatsapp") == 0.5
assert context_mod.app_success_rate("com.none.app") is None
assert context_mod.app_success_rate("") is None
ok("سياق آخر ٥ أوامر + نسب نجاح التطبيقات (M7B)", "أمر جديد → تسجيل ثم نتيجة")

# ٤٢) M7C — قراءة الشاشة: نوايا القراءة + تلخيص الشجرة + كشف المحتوى المرئي
assert planner.parse_steps("اقرا الشاشة")[0]["intent"] == "read_screen"
assert planner.parse_steps("اقرأ الشاشة")[0]["intent"] == "read_screen"
assert planner.parse_steps("read the screen")[0]["intent"] == "read_screen"
assert planner.parse_steps("وش مكتوب")[0]["intent"] == "read_screen"
_scr = {"ok": True, "active_package": "com.whatsapp",
        "ui_tree": [{"text": "المحادثات"}, {"desc": "زر البحث"},
                    {"text": "خالد: أهلاً"}, {"cls": "WebView"}]}
_s = planner.summarize_screen(_scr)
assert "المحادثات" in _s and "خالد" in _s and "com.whatsapp" in _s, _s
assert "محتوى ويب" in _s                                   # كشف WebView → إشارة الرؤية
assert "عناصر أخرى" not in _s                              # ثلاثة نصوص فقط
assert "لا نصوص مقروءة" in planner.summarize_screen({"ok": True, "ui_tree": []})
assert "تعذر" in planner.summarize_screen({"ok": False})
_many = {"ok": True, "ui_tree": [{"text": "نص {}".format(i)} for i in range(20)]}
assert "عناصر أخرى" in planner.summarize_screen(_many, max_items=10)
ok("قراءة الشاشة صوتاً (M7C)", "شجرة العناصر → ملخص منطوق + كشف محتوى مرئي")

# ٤٣) M7D — الأدوات المساعدة: صيغ نقية (بطارية/شبكة/وقت/رسائل/روابط)
import helpers
import datetime as _dt
assert helpers.format_battery({"percentage": 78, "status": "charging"}) == "البطارية 78% تُشحن الآن"
assert "مكتملة" in helpers.format_battery({"percentage": 100, "status": "full"})
assert helpers.format_battery({}) is None
assert "متصل" in helpers.format_wifi({"ssid": "HOME_NET", "speed": 54})
assert "مطفأ" in helpers.format_wifi({})
assert "ضعيفة" in helpers.format_wifi({"ssid": "X", "rssi": -90})
assert helpers.format_time(_dt.datetime(2026, 12, 23, 15, 5)) == "الساعة 03:05 مساءً"
assert helpers.sms_summary([]) == "لا رسائل مقروءة."
_sms = helpers.sms_summary([{"number": "0551234567", "text": "  أهلاً  بك   "}], limit=3)
assert "0551****67" in _sms and "أهلاً بك" in _sms, _sms
assert helpers.looks_like_url("youtube.com") is True
assert helpers.looks_like_url("https://example.com/x") is True
assert helpers.looks_like_url("www.google.com") is True
assert helpers.looks_like_url("واتساب") is False
assert helpers.looks_like_url("") is False
ok("صيغ الأدوات المساعدة (M7D)", "بطارية/شبكة/وقت/رسائل مقنعة + كشف الروابط")

# ٤٤) M7D — توجيه الأدوات + الرسائل لا تُقرأ إلا بموافقة صريحة
assert helpers.is_helper("كم البطارية") is True
assert helpers.is_helper("كم الساعة") is True
assert helpers.is_helper("وش الواي فاي") is True
assert helpers.is_helper("ذكرني بموعد الدكتور") is True
assert helpers.is_helper("اقرا الرسائل") is True
assert helpers.is_helper("افتح واتساب") is False
assert helpers.is_helper("اضغط موافق") is False
assert "موافقتك" in helpers.read_sms(confirm=None)            # بلا موافقة → رفض
assert "موافقتك" in helpers.read_sms(confirm=lambda q: False)  # رفض المستخدم → رفض
ok("توجيه الأدوات المساعدة (M7D)", "«اقرأ الرسائل» لا يجوز إلا بموافقة صريحة")

# ٤٥) M7E — تلخيص الإشعارات (محجوبة للتطبيقات المحروسة) + نية القراءة
assert planner.parse_steps("اقرا الاشعارات")[0]["intent"] == "read_notifications"
assert planner.parse_steps("read notifications")[0]["intent"] == "read_notifications"
_items = [{"package": "com.whatsapp", "title": "خالد", "text": "أهلاً"},
          {"package": "com.bank.app", "title": "OTP", "text": "123456"},
          {"package": "com.instagram.android", "title": "إعجاب جديد", "text": "أعجب بمنشورك"}]
_ns = helpers.notifications_summary(_items, limit=5,
                                    is_protected=lambda p: p == "com.bank.app")
assert "خالد" in _ns and "أهلاً" in _ns, _ns
assert "123456" not in _ns                       # محتوى البنك محجوب (رموز تحقق)
assert "أُخفي محتواه" in _ns
assert "إعجاب" in _ns
assert helpers.notifications_summary([]) == "لا إشعارات جديدة."
_many2 = [{"package": "com.x", "title": "عنوان {}".format(i), "text": ""} for i in range(8)]
assert "إشعارات أخرى" in helpers.notifications_summary(_many2, limit=5)
ok("تلخيص الإشعارات (M7E)", "قراءة صوتية + حجب إشعارات المحروسة (رموز البنك)")

# ٤٦) M8 — أقسام التقرير الموسع (دالة نقية)
_wake = {"hits": 10, "commands_sent": 8, "battery_pct": 40, "battery_low": False,
         "last_error": ""}
_asr = {"termux": {"n": 5, "accuracy": 0.8, "latency_ms": 900}}
_da = {"running": True, "commands_done": 7, "started_at": time.time() - 3600}
_apps = {"total": 42, "categories": {"messaging": 6, "media": 9}}
_astats = {"com.whatsapp": {"runs": 10, "ok": 8}, "com.instagram.android": {"runs": 4, "ok": 4}}
_lines = performance.extended_report_lines(wake=_wake, asr_results=_asr,
                                           daemon_status=_da, apps=_apps, app_stats=_astats)
_joined = "\n".join(_lines)
assert "10 سماع" in _joined and "8 أمر" in _joined and "80% إفادة" in _joined
assert "دقة 80%" in _joined and "900ms" in _joined
assert "يعمل" in _joined and "أوامر منفذة 7" in _joined
assert "42 تطبيقاً" in _joined
assert "com.whatsapp: 80%" in _joined
# الحالات الفارغة لا تنهار
_empty = performance.extended_report_lines()
assert any("غير متاحة" in l or "متوقف" in l or "لم تُقس" in l for l in _empty)
assert len(_empty) >= 3
ok("تقرير الأداء الموسع (M8)", "كلمة التنبيه + الصوت + الوكيل + التطبيقات")

# ٤٧) الجزء 3 — إصلاح SIGTERM المبتلع: المعالج يرفع حدثاً تفحصه حلقة الوكيل
# (كان المعالج يمر مرور الكرام وPEP 475 يعيد النوم — فكان --daemon-stop عديم التأثير
#  إذا لم يُنشأ ملف التوقف، والمشرف يعتمد على الإشارة)
daemon.TERM_EVENT.clear()
assert daemon.TERM_EVENT.is_set() is False
daemon.handle_sigterm(signal.SIGTERM, None)          # المحاكاة: وصل SIGTERM
assert daemon.TERM_EVENT.is_set() is True
daemon.TERM_EVENT.clear()                             # الحلقة تمسحه عند الخروج النظيف
# شرط توقف الحلقة يكشف الحدث أيضاً (مطابق لسطر run_daemon)
assert (daemon.stop_requested() or daemon.TERM_EVENT.is_set()) is False
daemon.TERM_EVENT.set()
assert (daemon.stop_requested() or daemon.TERM_EVENT.is_set()) is True
daemon.TERM_EVENT.clear()
ok("إيقاف الوكيل بـ SIGTERM (الجزء 3)", "المعالج يرفع TERM_EVENT والشرط يتوقف به فوراً")

# ٤٨) الجزء 3 — حد حجم جسم الطلب: Content-Length ضخم يُرفض 400 بلا قراءة ولا تعليق
_srv3 = daemon.make_server(lambda t: None, port=0)
threading.Thread(target=_srv3.serve_forever, daemon=True).start()
_base3 = "http://127.0.0.1:%d" % _srv3.server_address[1]
import socket as _socket
_sock = _socket.create_connection(("127.0.0.1", _srv3.server_address[1]), timeout=5)
_sock.sendall(
    b"POST /wake-command HTTP/1.1\r\nHost: localhost\r\n"
    b"X-Eiko-Token: daemon_unit0_token\r\n"
    b"Content-Type: application/json\r\n"
    b"Content-Length: 999999999\r\n\r\n"
)
_first = _sock.recv(4096).decode("utf-8", "replace")
_sock.close()
assert "400" in _first.split("\r\n")[0], _first
# والطلب الطبيعي ما زال مقبولاً بعد الرفض
assert _post(_base3 + "/wake-command", {"text": "افتح الكاميرا"},
             token="daemon_unit0_token") == 200
_srv3.stop()
ok("حد حجم جسم الطلب (الجزء 3)", "Content-Length فوق الحد → 400 فوري، والطبيعي يعمل")

# ٤٩) الجزء 3 — مهلة القراءة ترجع خطأً مفهوماً لا استثناء يقطع المهمة
# (كان TimeoutError يفلت من _get/_post فيطيح run_task كله)
class _SlowHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        time.sleep(1.5)
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def log_message(self, *a):
        pass
_slow_srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _SlowHandler)
threading.Thread(target=_slow_srv.serve_forever, daemon=True).start()
_old_base = phone.BASE
phone.BASE = "http://127.0.0.1:%d" % _slow_srv.server_address[1]
try:
    _res = phone._get("/ping", timeout=0.4)          # أقل من 1.5s → مهلة مضمونة
    assert isinstance(_res, dict) and _res.get("ok") is False, _res
    assert "مهلة" in str(_res.get("error", "")), _res
    _res2 = phone._post("/action", {"action": "tap"}, timeout=0.4)
    assert _res2.get("ok") is False
finally:
    phone.BASE = _old_base
    _slow_srv.shutdown()
ok("مهلة الاتصال خطأ مفهوم (الجزء 3)", "TimeoutError → قاموس خطأ بدل انهيار run_task")

# ٥٠) الجزء 4 — تصنيف أوامر واتساب (عربي/إنجليزي/مزيج) وتفكيك الإرسال
assert whatsapp.classify("ابعت لأمي على واتساب: أنا بالطريق")[0] == "send_whatsapp"
assert whatsapp.classify("send WhatsApp to Ali: I'm late")[0] == "send_whatsapp"
assert whatsapp.classify("ارسل في واتساب لسارة: مساء الخير")[0] == "send_whatsapp"
assert whatsapp.classify("افتح محادثة خالد")[0] == "open_whatsapp_chat"
assert "خالد" in whatsapp.classify("افتح محادثة خالد")[1]
assert whatsapp.classify("open chat with Khaled")[0] == "open_whatsapp_chat"
assert whatsapp.classify("اقرأ آخر رسالة من أمي")[0] == "read_whatsapp"
assert "أمي" in whatsapp.classify("اقرأ آخر رسالة من أمي")[1]
assert whatsapp.classify("read last message from Ali")[0] == "read_whatsapp"
assert whatsapp.classify("افتح واتساب")[0] is None          # فتح عادي ليس مهارة واتساب
assert whatsapp.classify("افتح الكاميرا")[0] is None
assert whatsapp.classify("اضغط تسجيل الدخول")[0] is None
assert whatsapp.classify("")[0] is None
# تفكيك الإرسال: مستلم + رسالة (صيغة النقطتين ثم العربية ثم الإنجليزية)
c, m = whatsapp.parse_send("ابعت لأمي على واتساب: أنا بالطريق")
assert c == "أمي" and m == "أنا بالطريق", (c, m)
c, m = whatsapp.parse_send("send WhatsApp to Ali: I'm late")
assert c == "Ali" and m == "I'm late", (c, m)
c, m = whatsapp.parse_send("ابعت لأمي أنا بالطريق")
assert c == "أمي" and "بالطريق" in m, (c, m)
c, m = whatsapp.parse_send("ابعت لأمي على واتساب")
assert c == "أمي" and m is None, (c, m)
c, m = whatsapp.parse_send("ابعت لسلعة على واتساب: وصلت؟")  # «ل» وسط كلمة لا تختطف
assert c == "سلعة" and m == "وصلت؟", (c, m)
# أمر مركب: كل جزء يصنف على حدة
chunks = whatsapp.split_chunks("افتح واتساب ثم ابعت لعلي على واتساب: متأخر")
assert len(chunks) == 2, chunks
assert whatsapp.classify(chunks[0])[0] is None
assert whatsapp.classify(chunks[1])[0] == "send_whatsapp"
ok("تصنيف وتفكيك أوامر واتساب (الجزء 4)", "عربي/إنجليزي/مزيج + مركب + بلا رسالة")

# ٥١) الجزء 4 — مطابقة المستلم (تطبيع عربي/رقم/غموض) واختيار التطبيق
_contacts = [
    {"name": "أمي", "number": "+966 50 123 4567"},
    {"name": "Khaled Ali", "number": "0555000111"},
    {"name": "خالد عمار", "number": "0555000222"},
    {"name": "خالد سالم", "number": "0555000333"},
]
best, close = whatsapp.match_contact("أمي", _contacts)
assert best is not None and best["number"].endswith("4567") and len(close) == 1
best, close = whatsapp.match_contact("خالد", _contacts)     # ثلاثة خالدات → غموض
assert best is None and len(close) >= 2, (best, close)
best, close = whatsapp.match_contact("555000111", _contacts)   # رقم مباشر
assert best is not None and best["name"] == "Khaled Ali", best
best, close = whatsapp.match_contact("خالد سالم", _contacts)
assert best is not None and best["number"] == "0555000333"
best, close = whatsapp.match_contact("شخص غريب تماما", _contacts)
assert best is None and close == []
assert whatsapp.match_contact("أمي", []) == (None, [])
assert whatsapp.match_contact("", _contacts) == (None, [])
assert whatsapp.digits_only("+966 50-123/4567") == "966501234567"
assert whatsapp.is_valid_number("+966501234567") is True
assert whatsapp.is_valid_number("12") is False
# اختيار التطبيق: العادي فقط / الاثنان مع تفضيل / الاثنان بلا تفضيل → سؤال
pkg, found, ask = whatsapp.resolve_app([{"package": "com.whatsapp"}])
assert pkg == "com.whatsapp" and ask is False
pkg, found, ask = whatsapp.resolve_app(
    [{"package": "com.whatsapp"}, {"package": "com.whatsapp.w4b"}], "business")
assert pkg == "com.whatsapp.w4b" and ask is False
pkg, found, ask = whatsapp.resolve_app(
    [{"package": "com.whatsapp"}, {"package": "com.whatsapp.w4b"}], None)
assert ask is True
pkg, found, ask = whatsapp.resolve_app([{"package": "com.other.app"}])
assert pkg is None and found == []
ok("مطابقة المستلم واختيار التطبيق (الجزء 4)", "غموض → قائمة مرشحين للسؤال + business/regular")

# ٥٢) الجزء 4 — حدود الإرسال (دقيقة/ساعة منزلقة — لا جماعي ولا بث)
rl = whatsapp.RateLimiter(max_per_minute=2, max_per_hour=10)
t0 = 100000.0
assert rl.allow(t0) is True
assert rl.allow(t0 + 5) is True
assert rl.allow(t0 + 10) is False          # ثالثة في الدقيقة مرفوضة
assert rl.allow(t0 + 61) is True           # نافذة الدقيقة انقضت
rl2 = whatsapp.RateLimiter(max_per_minute=5, max_per_hour=2)
for _ in range(2):
    assert rl2.allow(t0) is True
assert rl2.allow(t0 + 120) is False        # حد الساعة وصل قبل الدقيقة
assert rl2.remaining(t0) == 0
ok("حدود الإرسال (الجزء 4)", "2/دقيقة و10/ساعة افتراضياً — نافذة منزلقة")

# ٥٣) الجزء 4 — رابط wa.me + نص التأكيد + زر الإرسال في شجرة وهمية + تلخيص القراءة
url = whatsapp.build_wa_me_url("+966 50-123/4567", "أنا بالطريق")
assert url is not None and url.startswith("https://wa.me/966501234567?text="), url
assert "%D8%A3" in url or "%D8" in url                     # النص معياري percent-encoding
assert whatsapp.build_wa_me_url(None) is None
assert whatsapp.build_wa_me_url("12") is None
_q = whatsapp.confirmation_text("أمي", "أنا بالطريق")
assert "أمي" in _q and "أنا بالطريق" in _q and "نعم" in _q  # المستلم والنص حرفياً ثم نعم/لا
# شجرة واجهة وهمية: المعرّف أولاً ثم الوصف ثم النص (عربي/إنجليزي/إيطالي)
_tree = [
    {"res": "conversation_entry_send", "clickable": True},
    {"desc": "إرسال", "clickable": True},
    {"text": "Send"},
]
_btn = whatsapp.send_button_candidates(_tree)
assert _btn.get("res") == "conversation_entry_send", _btn
_btn = whatsapp.send_button_candidates([{"desc": "Invia"}, {"text": "send"}])
assert _btn is not None and _btn.get("desc") == "Invia"
_btn = whatsapp.send_button_candidates([{"desc": "إرسال"}, {"text": "إرسال"}])
assert _btn is not None and _btn.get("desc") == "إرسال"
assert whatsapp.send_button_candidates([{"text": "رسالة طويلة ليست زر إرسال إطلاقاً"}]) is None
assert whatsapp.send_button_candidates([]) is None
assert whatsapp.summarize_read(["رسالة أولى", "رسالة ثانية"], "أمي").startswith("آخر رسائل أمي")
assert "محروس" in whatsapp.summarize_read(["س"], "أمي", is_protected=True)
assert "لا رسائل" in whatsapp.summarize_read([])
_notes = [{"package": "com.whatsapp", "title": "أمي", "text": "وصلتي السلام"},
          {"package": "com.whatsapp.w4b", "title": "علي", "text": "تمام"},
          {"package": "com.instagram.android", "title": "غير ذي صلة", "text": "x"}]
_found = whatsapp.message_from_notifications(_notes, contact_query="أمي")
assert len(_found) == 1 and _found[0]["text"] == "وصلتي السلام", _found
assert len(whatsapp.message_from_notifications(_notes)) == 2
assert whatsapp.message_from_notifications([]) == []
# السجل: المستلم والوقت والنتيجة — نص الرسالة لا يُكتب أبداً
_log = os.path.join(TEST_DATA, "wa_sends.log")
whatsapp.log_send(_log, "أمي", True, "com.whatsapp")
with open(_log, "r", encoding="utf-8") as f:
    _line = f.read()
assert "أمي" in _line and "com.whatsapp" in _line
ok("روابط وتأكيد وأزرار وسجل (الجزء 4)", "wa.me معياري + اختيار المعرّف أولاً + سجل بلا محتوى")

# ٥٤) الجزء 4 — مسار الإرسال الكامل بهاتف وهمي: نجاح/رفض/غموض/حد/فشل آمن
class _FakeWaPhone(object):
    """هاتف وهمي: يسجل الإجراءات ويرد بشجرة واتساب وهمية"""
    def __init__(self, contacts=None, chat_messages=None, send_ok=True):
        self.calls = []
        self._contacts = contacts or [{"name": "أمي", "number": "+966501234567"}]
        self._chat = chat_messages
        self._send_ok = send_ok
    def apps(self):
        return {"ok": True, "apps": [{"app": "واتساب", "package": "com.whatsapp"}]}
    def contacts(self):
        return list(self._contacts)
    def do(self, action, args=None, timeout=None):
        self.calls.append((action, dict(args or {})))
        if action == "wa_press_send" and not self._send_ok:
            return {"ok": False, "error": "لم أجد زر الإرسال"}
        if action == "read_chat":
            return {"ok": True, "package": "com.whatsapp",
                    "messages": self._chat or [], "count": len(self._chat or [])}
        return {"ok": True, "detail": action}

_asked = []
def _yes(q):
    _asked.append(q)
    return True

whatsapp.reset_rate_limiter()
security.CONFIG["whatsapp"] = {"default_app": "regular", "max_per_minute": 3, "max_per_hour": 10}
_fp = _FakeWaPhone(chat_messages=["أنا بالطريق"])
_res = whatsapp.handle("ابعت لأمي على واتساب: أنا بالطريق", phone=_fp, confirm_fn=_yes)
assert _res.get("success") is True, _res
# التأكيد قرأ المستلم والرسالة حرفياً
assert any("أمي" in q and "أنا بالطريق" in q for q in _asked), _asked
# المسار أ: رابط wa.me الرسمي ثم زر الإرسال ثم تحقق
_actions = [a for a, _ in _fp.calls]
assert "open_url" in _actions and "wa_press_send" in _actions, _fp.calls
_url_used = dict(_fp.calls[_actions.index("open_url")][1]).get("url", "")
assert _url_used.startswith("https://wa.me/966501234567?text="), _url_used
# رفض المستخدم = لا ضغطة إرسال ولا رابط
_fp2 = _FakeWaPhone()
_res2 = whatsapp.handle("ابعت لأمي على واتساب: أنا بالطريق", phone=_fp2, confirm_fn=lambda q: False)
assert _res2.get("success") is False
assert "wa_press_send" not in [a for a, _ in _fp2.calls], _fp2.calls
# غموض الاسم → سؤال «أيهما تقصد؟» ثم إرسال للمناسب
_fp3 = _FakeWaPhone(contacts=[
    {"name": "خالد عمار", "number": "0555000222"},
    {"name": "خالد سالم", "number": "0555000333"}], chat_messages=["هلا"])
_asked3 = []
_res3 = whatsapp.handle("ابعت لخالد على واتساب: هلا", phone=_fp3,
                        confirm_fn=lambda q: (_asked3.append(q) or True))
assert any("أيهما" in q for q in _asked3), _asked3
assert _res3.get("success") is True, _res3
# فشل آمن: زر الإرسال غير موجود → نجاح False ورسالة واضحة ولا ادعاء إرسال
_fp4 = _FakeWaPhone(send_ok=False)
_res4 = whatsapp.handle("ابعت لأمي على واتساب: تجربة", phone=_fp4, confirm_fn=lambda q: True)
assert _res4.get("success") is False and "لم أضغط" in _res4.get("summary", ""), _res4
# حد الإرسال: الرسالة الثانية في نفس الدقيقة تُمنع
whatsapp.reset_rate_limiter()
security.CONFIG["whatsapp"] = {"default_app": "regular", "max_per_minute": 1, "max_per_hour": 10}
_fp5 = _FakeWaPhone(chat_messages=["رسالة أولى"])
_r1 = whatsapp.handle("ابعت لأمي على واتساب: رسالة أولى", phone=_fp5, confirm_fn=lambda q: True)
_r2 = whatsapp.handle("ابعت لأمي على واتساب: رسالة ثانية", phone=_fp5, confirm_fn=lambda q: True)
assert _r1.get("success") is True and "حد الإرسال" in _r2.get("summary", ""), (_r1, _r2)
assert "wa_press_send" not in [a for a, _ in _fp5.calls[3:]], "الثانية يجب أن تُمنع قبل الإرسال"
whatsapp.reset_rate_limiter()
security.CONFIG["whatsapp"] = {"default_app": "regular", "max_per_minute": 3, "max_per_hour": 10}
# قراءة رسالة من الإشعارات باسم شخص
class _FakeReadPhone(object):
    def apps(self):
        return {"ok": True, "apps": [{"app": "واتساب", "package": "com.whatsapp"}]}
    def notifications(self, limit=30):
        return {"ok": True, "notifications": [
            {"package": "com.whatsapp", "title": "أمي", "text": "وصلتي السلام"}]}
    def do(self, action, args=None, timeout=None):
        return {"ok": False}
_res6 = whatsapp.handle("اقرأ آخر رسالة من أمي", phone=_FakeReadPhone(), confirm_fn=None)
assert _res6.get("success") is True and "وصلتي" in _res6.get("summary", ""), _res6
# قراءة داخل تطبيق محروس → رفض صوتي
_res7 = whatsapp.handle("اقرأ آخر رسالة من أمي", phone=_FakeReadPhone(),
                        confirm_fn=None, is_protected_fn=lambda p: True)
assert "محروس" in _res7.get("summary", ""), _res7
ok("مسار الإرسال الكامل بهاتف وهمي (الجزء 4)", "تأكيد حرفي + رابط رسمي + رفض/غموض/حد/فشل آمن")

# ٦٣) الوكيل الجديد — فحص بلا رمز (/health و/ping) + المسار القديم 404 + إيقاف طارئ
def _get_json(url, token=None):
    headers = {"X-Eiko-Token": token} if token else {}
    req = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, json.loads(r.read().decode("utf-8") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8") or "{}")
        except Exception:
            return e.code, {}

_got4 = []
_srv4 = daemon.make_server(lambda t: _got4.append(t), port=0)
threading.Thread(target=_srv4.serve_forever, daemon=True).start()
_base4 = "http://127.0.0.1:%d" % _srv4.server_address[1]
# فحص سريع بلا رمز — أول ما يجربه --doctor والمستخدم يدوياً
_c4, _j4 = _get_json(_base4 + "/health")
assert _c4 == 200 and _j4.get("ok") is True and _j4.get("running") is True, (_c4, _j4)
assert _j4.get("api") == daemon.API_VERSION and "port" in _j4, _j4
_c4, _j4 = _get_json(_base4 + "/ping")
assert _c4 == 200 and _j4.get("pong") is True and _j4.get("pid") == os.getpid(), (_c4, _j4)
# المحميات تطلب رمز الإقران
_c4, _j4 = _get_json(_base4 + "/status")
assert _c4 == 401 and "unauthorized" in _j4.get("error", ""), (_c4, _j4)
# المسار القديم /command → 404 JSON صريح (لا ردّ فراغ أبداً)
_c4 = _post(_base4 + "/command", {"text": "افتح الكاميرا"}, token="daemon_unit0_token")
assert _c4 == 404, _c4
# /cancel: إلغاء الأمر الجاري بلمس ملف الإلغاء — بلا تنفيذ جديد
cancel_mod.clear()
_c4, _j4 = _get_json(_base4 + "/status", token="daemon_unit0_token")
assert _c4 == 200 and _j4.get("ok") is True and _j4.get("api") == daemon.API_VERSION, (_c4, _j4)
_c4 = _post(_base4 + "/cancel", {}, token="daemon_unit0_token")
assert _c4 == 200, _c4
assert cancel_mod.requested() is True, "لمس ملف الإلغاء لازم"
cancel_mod.clear()
# /shutdown: إيقاف نظيف — ملف التوقف + حدث الإشارة
_c4 = _post(_base4 + "/shutdown", {}, token="daemon_unit0_token")
assert _c4 == 200, _c4
assert daemon.stop_requested() or daemon.TERM_EVENT.is_set(), "الإيقاف لم يُسجَّل"
daemon.clear_stop()
daemon.TERM_EVENT.clear()
# /shutdown بلا رمز → 401 بلا أي أثر
_c4 = _post(_base4 + "/shutdown", {})
assert _c4 == 401, _c4
assert not daemon.stop_requested(), "بلا رمز لا يجوز الإيقاف"
_srv4.stop()
ok("الجسر الموحد: /health //ping بلا رمز + 404 للمسار القديم + /cancel //shutdown (الوكيل)",
   "فحص سريع للطبيب + كل الردود JSON + الإيقاف الطارئ برمز فقط")

# ٦٤) الوكيل الجديد — عبارات إيقاف الجلسة و anti-loop والمخطط الصارم
_got5 = []
_srv5 = daemon.make_server(lambda t: _got5.append(t), port=0)
threading.Thread(target=_srv5.serve_forever, daemon=True).start()
_base5 = "http://127.0.0.1:%d" % _srv5.server_address[1]
# عبارة إيقاف («توقف») → إلغاء فوري بلا تنفيذ أمر جديد
_got5.clear()
_r5 = _post(_base5 + "/wake-command", {"text": "توقف", "await": True},
            token="daemon_unit0_token")
assert _r5 == 200, _r5
assert _got5 == [], _got5
# نص فريد يتكرر حتى الحد (3) → الثالثة تُتجاهل (anti-loop: التطبيق يسمع نفسه)
_UNIQUE = "افتح تطبيق الاختبار الفريد رقم خمسة"
_r5 = _post(_base5 + "/wake-command", {"text": _UNIQUE, "await": True},
            token="daemon_unit0_token")
assert _r5 == 200, _r5
_r5 = _post(_base5 + "/wake-command", {"text": _UNIQUE, "await": True},
            token="daemon_unit0_token")
assert _r5 == 200, _r5
assert len(_got5) == 2, _got5                       # الاثنتان الأوليان نُفذتا
_r5 = _post(_base5 + "/wake-command", {"text": _UNIQUE, "await": True},
            token="daemon_unit0_token")
assert _r5 == 200, _r5                              # الرد 200 لكن مع ignored
assert len(_got5) == 2, "الرد الثالث يجب أن يُتجاهل (anti-loop)"      # لا تنفيذ ثالث
# مخطط صارم: جسم ليس object → 400، و"text" ليس نصاً → 400
assert _post(_base5 + "/wake-command", ["قائمة"], token="daemon_unit0_token") == 400
assert _post(_base5 + "/wake-command", {"text": 42}, token="daemon_unit0_token") == 400
assert _post(_base5 + "/wake-command", {"audio_base64_wav": 7}, token="daemon_unit0_token") == 400
_srv5.stop()
ok("عبارات الإيقاف وanti-loop والمخطط الصارم (الوكيل)",
   "«توقف» يلغي بلا تنفيذ + التكرار الثالث يُتجاهل + المخطط الخاطئ 400")

# ٦٥) الوكيل الجديد — أدوات نقية: السجل وفحص التطبيق وstop_process
os.environ["EIKO_DAEMON_LOG"] = os.path.join(TEST_DATA, "daemon_test.log")
try:
    assert daemon.log_path() == os.environ["EIKO_DAEMON_LOG"], daemon.log_path()
finally:
    os.environ.pop("EIKO_DAEMON_LOG", None)
_homes = daemon.log_path()
assert os.path.isabs(_homes), _homes                # بلا بيئة → مسار مطلق في البيت
# تهيئة السجل لا تضاعف المعالجات مهما تكرر الاستدعاء
daemon.setup_logging()
daemon.setup_logging()
_n_fh = sum(1 for h in daemon.LOG.handlers if isinstance(h, logging.FileHandler))
assert _n_fh <= 1, [type(h).__name__ for h in daemon.LOG.handlers]
assert daemon.is_stop_phrase("توقف") is True
assert daemon.is_stop_phrase("انتهيت يا إيكو") is True
assert daemon.is_stop_phrase("Stop please") is True
assert daemon.is_stop_phrase("افتح الكاميرا") is False
assert daemon.is_stop_phrase("") is False and daemon.is_stop_phrase(None) is False
_sc = daemon.session_config()
assert _sc.get("anti_loop_max_similar") == 3 and "stop_phrases" in _sc, _sc
# app_ping لا يستثني أبداً (هاتف غير موجود → False بهدوء)
assert daemon.app_ping(timeout_hint=None) is False
# stop_process: PID ميت = نجاح فوري، PID غير صالح = رفض
assert daemon.stop_process(999999) is True          # PID ميت يُعد منتهياً
assert daemon.stop_process(None) is False and daemon.stop_process(1) is False
# http_get_json على منفذ لا يستمع → قاموس خطأ لا استثناء
_res = daemon.http_get_json("http://127.0.0.1:1/health", timeout=0.5)
assert isinstance(_res, dict) and _res.get("ok") is False, _res
ok("أدوات الوكيل النقية: السجل وفحص التطبيق وstop_process (الوكيل)",
   "مسار سجل مطلق + بلا معالجات مكررة + لا استثناءات في الفحص والإيقاف")

print()
print("=" * 48)
print("كل الاختبارات نجحت ({} اختباراً).".format(PASSED))
print("=" * 48)
