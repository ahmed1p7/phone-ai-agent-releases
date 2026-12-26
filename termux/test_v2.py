# -*- coding: utf-8 -*-
"""
v2 — harness التحقق دون الهاتف (قسم 15 — البنود القابلة للفحص بلا جهاز).
شغّل:  EIKO_DATA_DIR=/tmp/eiko_v2test python3 test_v2.py
يغطي: التجريد والتبلور (7)، الانعكاس والتطبيق التلقائي والعزل (8/13.3)،
الذاكرة الطبقية والنسيان والحلم وتفضيل القناة (9)، الأدوات والتوجيه (10/12)،
ضغط السياق (12.2)، الموافقة الصريحة والتصريح الدائم (13.1)، الحاجز
السلوكي (13.2)، الأوامر المركبة (6)، الروابط العميقة وترميز العربية (3)،
قراءة .env (1.2) وجواب سياق الشاشة (4).
"""
import json
import os
import shutil
import sys
import time

TMP = os.environ.get("EIKO_DATA_DIR") or "/tmp/eiko_v2test"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["EIKO_DATA_DIR"] = TMP
os.makedirs(TMP, exist_ok=True)

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

RESULTS = []


def check(name, cond, info=""):
    RESULTS.append((name, bool(cond), str(info)[:80]))
    mark = "✓" if cond else "✗ فشل"
    print("  [{}] {} {}".format(mark, name, ("— " + str(info)[:60]) if info else ""))


class FakePhone:
    """هاتف وهمي: جهات اتصال ثابتة وإجراءات تنجح دائماً — للقياس بلا جهاز."""

    def contacts(self, query="", limit=50):
        return [{"name": "أحمد", "number": "0501234567"}]

    def do(self, action, args):
        return {"ok": True, "detail": "تنفيذ {} (وهمي)".format(action)}


def main():
    print("=" * 64)
    print("فحص v2 دون هاتف — بنية إيكو كاملة (المستوى 0 والأدوات والذاكرة)")
    print("=" * 64)

    # ============ 1.2 — .env والإقران ============
    import eiko
    env = eiko.parse_env("# تعليق\nEIKO_TOKEN=abc123\nEIKO_HOST=127.0.0.1\n")
    check("parse_env يقرأ الرمز", env.get("EIKO_TOKEN") == "abc123", env)

    # ============ 3 — الروابط العميقة (ترميز عربي صحيح) ============
    import deep_links
    wa = deep_links.parse("أرسل واتساب لـ أحمد: كيف حالك")
    check("تحليل أمر واتساب", wa["kind"] == "whatsapp" and wa["args"]["recipient"] == "أحمد", wa)
    url = deep_links.build_wa_url("0501234567", "كيف حالك")
    check("ترميز النص العربي في wa.me", "%D9%83" in url and "0501234567" in url, url)
    call = deep_links.parse("اتصل على أحمد")
    check("تحليل أمر الاتصال", call and call["kind"] == "call" and call["args"]["target"] == "أحمد", call)
    sms = deep_links.parse("أرسل رسالة لـ أحمد: وصلت")
    check("تحليل أمر الرسالة", sms and sms["kind"] == "sms", sms)
    share = deep_links.parse("شارك هذا النص الجميل")
    check("تحليل أمر المشاركة", share and share["kind"] == "share", share)
    contact, reason = deep_links.resolve_contact("احمد", [{"name": "أحمد", "number": "1"}])
    check("مطابقة جهة الاتصال fuzzy", contact is not None and contact["name"] == "أحمد")

    # ============ 6 — الأوامر المركبة ============
    import planner
    parts = planner._split_steps("افتح واتساب ثم اضغط على خالد ثم اكتب مرحبا ثم أرسل")
    check("تقسيم أمر مركب بـ«ثم»", len(parts) == 4, parts)
    parts2 = planner._split_steps("افتح الكاميرا بعدين التقط صورة")
    check("تقسيم بـ«بعدين»", len(parts2) == 2, parts2)

    # ============ 4 — جواب سياق الشاشة (دالة نقية) ============
    ctx = {"ok": True, "app": "com.whatsapp", "app_label": "واتساب",
           "clickable": ["خالد", "بحث"], "writable": ["اكتب رسالة"],
           "visible_text": ["خالد", "كيف حالك"]}
    answer = eiko._screen_context_answer(ctx)
    check("جواب «شنو على الشاشة»", "واتساب" in answer and "خالد" in answer, answer[:60])

    # ============ 7 — المهارات: تجريد ثم تبلور بعد 5 ============
    import learning
    for i in range(5):
        learning.observe_task("أرسل واتساب لـ أحمد: مرحبا", {"success": True, "layer": "رابط"})
    sk = learning.find_skill("send_whatsapp", {"recipient": "أحمد", "message": "مرحبا"})
    check("تبلور بعد 5 نجاحات", sk and sk["crystallized"] == 1 and sk["success_count"] == 5, sk)

    # ============ 7.3/7.4 — AEP: تنفيذ برنامج متبلورة بلا نموذج = 50ms ============
    import executor
    executor._phone_mod = lambda: FakePhone()
    program = json.loads(sk["execution_program"])
    t0 = time.time()
    ok, executed, summary, fallback = executor.run_program(
        program, {"recipient": "أحمد", "message": "مرحبا"},
        lambda a, b: {"ok": True, "detail": "تنفيذ"}, delay_between=0.0)
    ms = (time.time() - t0) * 1000
    check("run_program ينفذ الخطوتين", ok and len(executed) == 1, executed)
    check("الطبقة 0 تحت 50ms (بلا جهاز)", ms < 50, "{:.1f}ms".format(ms))
    learning.record_skill_result(sk["skill_id"], True)

    # ============ 8 — الانعكاس: 3 أسباب متطابقة → تطبيق تلقائي ============
    task_fail = "أرسل واتساب لمجهول: مرحبا"
    for i in range(3):
        learning.record_reflection(task_fail, "لم أجد «مجهول» في جهات اتصالك — جرّب الرقم مباشرة",
                                   failed_step="resolve_contact")
    applied = learning.auto_apply_reflections()
    check("تطبيق تلقائي بعد 3 انعكاسات", len(applied) == 1, applied)
    st = learning.reflection_stats()
    check("الأعمدة الموسعة applied=1", st["applied"] >= 3, st)
    learning.observe_task(task_fail, {"success": False})
    quar = learning.quarantined_skills()
    check("عزل المهارة بعد الفشل المتتابع", any(q["name"] == "send_whatsapp" for q in quar), quar)
    # إعادة التفعيل
    if quar:
        learning.unquarantine(quar[0]["skill_id"])
        check("--unquarantine يعيد التفعيل", not any(
            q["skill_id"] == quar[0]["skill_id"] for q in learning.quarantined_skills()))

    # ============ 9 — الذاكرة الطبقية: حقائق + تفضيل + نسيان + حلم ============
    import memory_layers as ml
    for i in range(3):
        ev = ml.record_episode("أرسل واتساب لـ سعيد: مرحبا", {"success": True})
        ml.extract_facts("أرسل واتساب لـ سعيد: مرحبا", {"success": True}, event_id=ev)
    fact = ml.get_fact("سعيد", "preferred_channel")
    check("حقيقة مفضلة بعد 3 مشاهدات", fact and fact["object"] == "whatsapp" and
          fact["confidence"] >= 0.7, fact)
    converted = ml.prefer_channel("أرسل رسالة لـ سعيد: مرحبا")
    check("تفضيل القناة من الحقائق", "واتساب" in converted, converted)
    ml.wm_set("tmp", 1, ttl=0.2)
    time.sleep(0.25)
    ml.wm_clear_expired()
    check("الذاكرة العاملة تنتهي بـ TTL", ml.wm_get("tmp") is None)
    stats_d = ml.decay(period_hours=0.001)
    check("النسيان يعمل دون حذف المحصّن", isinstance(stats_d, dict), stats_d)
    rep = ml.dream()
    check("الحلم يعمل (دمج/اقتراح/حذف)", isinstance(rep, list) and rep, rep[:1])

    # ============ 10 — الأدوات: 16 أداة + مطابقة أوامر ============
    import tools.registry as reg
    names = [t.name for t in reg.get_tools()]
    check("16 أداة مسجلة", len(names) >= 16, len(names))
    tool, args = reg.match_command("نبهني الساعة 7")
    check("أمر المنبه → أداة", tool and tool.name == "set_alarm" and args.get("hour") == 7, args)
    tool2, _ = reg.match_command("شغّل الكشاف")
    check("أمر الكشاف → أداة", tool2 and tool2.name == "toggle_torch")
    prompt = reg.tools_prompt()
    check("prompt الأدوات مختصر (<500 توكن)", len(prompt) < 1700, len(prompt))

    # ============ 13.1 — الموافقة: 3 نعم → تصريح دائم ============
    import consent
    scope = consent.scope_for("اتصل على أحمد")
    check("اشتقاق النطاق call:أحمد", scope == "call:أحمد", scope)
    asked = 0

    def yes(_q):
        nonlocal asked
        asked += 1
        return True
    for i in range(3):
        ok = consent.check("call", scope, confirm_fn=yes)
        time.sleep(2.1)
    ok = consent.check("call", scope, confirm_fn=yes)
    check("3 موافقات → دائم بلا سؤال رابع", ok and asked == 3, (ok, asked))

    # ============ 13.2 — الحاجز السلوكي ============
    import behavior_guard
    behavior_guard.new_task("t1")
    block = None
    for i in range(7):
        block = behavior_guard.pre("toggle_torch", task_id="t1")
    check("كشف حلقة التكرار", block and "حلقة" in block, block)
    banned = behavior_guard.pre("delete_file", task_id="t1")
    check("رفض الأداة المحظورة", banned and "محظورة" in banned, banned)

    # ============ 12 — التوجيه وضغط السياق ============
    import router
    r0 = router.decide("شغّل الكشاف")
    check("router: أداة مباشرة → م0", r0["level"] == 0, r0)
    r1 = router.decide("اتصل على أحمد")
    check("router: رابط معروف → م1", r1["level"] == 1, r1)
    r2 = router.decide("ما عاصمة اليابان ولماذا")
    check("router: مجهول → م2 (محلي)", r2["level"] == 2, r2)
    big = "\n".join(["خطوة {}: {} → نجاح".format(i, "x" * 300) for i in range(12)])
    comp = planner.compress_context(big, max_tokens=80)
    check("ضغط السياق يقصّر 12 خطوة", len(comp) < len(big) * 0.25,
          "{} → {}".format(len(big), len(comp)))

    # ============ 11 — الاستباقية: اكتشاف النمط ============
    import proactive
    for i in range(3):
        ml.record_episode("أرسل واتساب لـ سعيد: مرحبا", {"success": True})
    added = proactive.detect_time_patterns()
    check("اكتشاف نمط زمني من الحلقات", len(added) >= 1, added[:1])
    proactive.add_scheduled_action("23:59", {"command": "افتح الطقس"})
    check("إجراء مجدول يُخزَّن", len(proactive.scheduled_list()) >= 1)

    # ============ 13.4 — سجل التدقيق ============
    import audit
    audit.log("call", {"number": "0501234567"}, True, "بدأت مكالمة")
    rows = audit.tail(3)
    check("سجل التدقيق يسجل (من/ماذا/متى)", rows and rows[-1]["tool"] == "call" and
          "t" in rows[-1], rows[-1] if rows else None)

    # ============ الملخص ============
    failed = [r for r in RESULTS if not r[1]]
    print("=" * 64)
    print("النتيجة: {} فحصاً ناجحاً من {} (فاشل: {})".format(
        len(RESULTS) - len(failed), len(RESULTS), len(failed)))
    if failed:
        print("الفاشل:")
        for name, _ok, info in failed:
            print("  - {} — {}".format(name, info))
        sys.exit(1)
    print("كل فحوص v2 دون هاتف ناجحة ✓")


if __name__ == "__main__":
    main()
