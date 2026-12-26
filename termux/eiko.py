# -*- coding: utf-8 -*-
"""
إيكو — الوكيل الرئيسي (Termux).

سلّم السرعة الإلزامي — أولوية تنفيذ أي أمر:
  (أ) مطابقة مهمة محفوظة  → تنفيذ فوري (< 50ms)
  (ب) شجرة العناصر + بحث نصي → تنفيذ فوري (50-200ms)
  (ج) نموذج نصي صغير محلي (Qwen2.5-1.5B عبر llama.cpp) → 1-2s
  (د) رؤية سحابية (Gemini Flash) → فقط إذا لزم (مطفأة افتراضياً — cloud_vision)
  (هـ) رؤية محلية (Qwen2-VL-2B) → فقط بدون إنترنت

قواعد الصورة (قاعدة السرعة رقم 1 و 3): شجرة العناصر هي المصدر الأساسي —
لا لقطة شاشة إلا إذا فشلت الشجرة أو طلبها المستخدم صراحة، وقبل إرسال أي
صورة لطبقة بصرية تُحجب حقول كلمات المرور (من جهة التطبيق) ويُسجَّل سبب
استخدامها في logs/performance.log.

كل مهمة تُسجَّل بطبقتها وزمنها (performance.py) والتقرير الأسبوعي:
  python eiko.py --report

أمثلة تشغيل:
  python eiko.py "افتح إنستغرام"
  python eiko.py --connect          # الميزة 1 — الإقران من .env ثم تحقق فوري «✅ إيكو جاهز»
  python eiko.py "اتصل على 06xxxxxxxx"   # الميزة 2 — رابط عميق محلي (اتصال/واتساب/رسائل)
  python eiko.py "اضغط تسجيل الدخول" --verbose
  python eiko.py --listen            # وضع الاستماع: «يا إيكو افتح واتساب»
  python eiko.py --interactive        # محادثة نصية سطر بسطر
  python eiko.py --stats              # إحصائيات الذاكرة
  python eiko.py --layers             # حالة الطبقات الخمس
  python eiko.py --report             # تقرير الأداء الأسبوعي
  python eiko.py --asr-status         # (M1) حالة محركات التعرف الصوتي
  python eiko.py --stt-probe          # (M1) اكتشاف دعم -l في termux-speech-to-text
  python eiko.py --asr-test           # (M1) قياس محركات الصوت على أوامرك
  python eiko.py --daemon-start       # (M2) الوكيل الدائم: قفل إيقاظ + إشعار + إعادة تشغيل
  python eiko.py --daemon-status      # (M2) حالة الوكيل الدائم
  python eiko.py --daemon-stop        # (M2) إيقاف الوكيل الدائم
  python eiko.py --wake-test          # (M3) فحص خدمة كلمة التنبيه في التطبيق
  python eiko.py --wake-calibrate     # (M3) معايرة حد السكون لأرضية ضجيجك
  python train.py demo "اسم_المهمة"   # تعليم مهمة جديدة (وضع العرض)
"""
import argparse
import base64
import json
import os
import signal
import subprocess
import sys
import time

import asr
import brain
import cancel as cancel_mod
import context as context_mod
import daemon
import executor
import app_registry
import helpers
import learning
import local_models
import pattern_detector
import performance
import phone
import planner
import secrets_store
import security
import voice
import whatsapp
import paths


# ================= أدوات مساعدة =================

def parse_env(text):
    """
    الميزة 1 — قراءة ملف .env بسيط (KEY=VALUE) — دالة نقية للأسطر:
    تتجاهل التعليقات والأسطر الفارغة وتنزع علامات الاقتباس الحافة.
    المفاتيح المتوقعة: EIKO_TOKEN (وEIKO_HOST/EIKO_PORT اختيارياً للمستقبل).
    """
    out = {}
    for line in (text or "").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if key.strip():
            out[key.strip()] = value
    return out


def connect_from_env(env_path=None):
    """
    الميزة 1 — الإقران من .env: يقرأ EIKO_TOKEN ويخزنه في ملف الأسرار ثم
    يتحقق فورياً من قبول التطبيق له. نجاح = «✅ إيكو جاهز».
    يرجع True عند الإقران المكتمل.
    """
    here = os.path.dirname(os.path.abspath(__file__))
    path = env_path or os.path.join(here, ".env")
    try:
        with open(path, "r", encoding="utf-8") as f:
            env = parse_env(f.read())
    except FileNotFoundError:
        print("لا يوجد ملف .env — انسخ أمر التثبيت الكامل من تطبيق إيكو (زر النسخ)")
        print("  أو يدوياً: echo \"EIKO_TOKEN=<الرمز>\" > .env")
        return False
    token = env.get("EIKO_TOKEN", "").strip()
    if not token:
        print("ملف .env موجود لكن EIKO_TOKEN فارغ — انسخ الأمر الكامل من شاشة إقران إيكو.")
        return False
    secrets_store.set_key("control_token", token)
    print("حُفظ رمز الإقران من .env في: " + secrets_store.path())
    res = phone.ping()
    if res.get("ok"):
        print("✅ إيكو جاهز — التطبيق يقبل الرمز والخادم يعمل على 127.0.0.1:8080")
        print("جرّب الآن: python eiko.py \"افتح الكاميرا\"")
        return True
    if res.get("auth_required"):
        print("✗ التطبيق يرفض الرمز — أعد نسخ أمر التثبيت من شاشة إيكو (يُولد رمز جديد بإعادة التثبيت/مسح البيانات)")
    else:
        print("✗ الرمز مخزن لكن تطبيق إيكو غير متصل: فعّل خدمة التحكم من التطبيق ثم أعد --connect")
    return False


def _wait_phone_ready():
    """التأكد أن تطبيق إيكو والخادم متصلان قبل البدء"""
    if phone.wait_app(8):
        return True
    print("تطبيق «إيكو» غير متصل. تحقق من:")
    print("  1) تفعيل الخدمة: الإعدادات ← إمكانية الوصول ← الخدمات المثبتة ← إيكو ← تشغيل")
    print("  2) فتح تطبيق «إيكو» والتأكد أن الحالة: الخدمة تعمل")
    return False


def _apps_line():
    """سطر مختصر بقائمة التطبيقات يساعد النماذج في open_app"""
    try:
        res = phone.apps()
        if res.get("ok"):
            pairs = [
                "{}={}".format(a.get("app", ""), a.get("package", ""))
                for a in res.get("apps", [])[:80]
            ]
            return "قائمة التطبيقات المتاحة (الاسم=الحزمة): " + "؛ ".join(pairs)
    except Exception:
        pass
    return ""


def _execute(action, args, confirm_fn=None):
    """تنفيذ إجراء واحد بعد فحصه أمنياً (تأكيد/رفض عند الخطورة)"""
    # M4 — نمرر التطبيق النشط حتى تُمنع اللقطات/الكتابة داخل التطبيقات المحروسة
    decision, reason = security.check_action(
        action, args, active_package=phone.LAST_ACTIVE_PACKAGE)
    if decision == "deny":
        print("   مرفوض أمنياً: " + reason)
        return {"ok": False, "error": "ممنوع: " + reason}
    if decision == "ask":
        if confirm_fn is not None:
            ok = confirm_fn("الإجراء {} — {}".format(action, reason))
        else:
            ok = security.confirm("الإجراء {} — {}".format(action, reason))
        if not ok:
            print("   رفض المستخدم الإجراء.")
            return {"ok": False, "error": "رفض المستخدم"}
    res = phone.do(action, args)
    # M4 — تتبع آخر استخدام للتطبيق المفتوح (ترتيب مطابقة أفضل)
    if res.get("ok") and action == "open_app":
        try:
            app_registry.update_last_used(
                str(args.get("app", args.get("package", "")) or ""))
        except Exception:
            pass
    return res


def _capture_masked():
    """
    التقاط لقطة محجوبة الحساس + سبب الاستخدام (قاعدة السرعة رقم 3).
    تُستدعى فقط من الطبقات البصرية (د/هـ) بعد استنفاد خيارات الشجرة،
    أو عندما يطلب النموذج/المستخدم صراحة إجراء screenshot.
    """
    res = phone.screenshot(mask=True)
    if res.get("ok") and res.get("image_base64_jpeg"):
        b64 = res["image_base64_jpeg"]
        path = None
        try:
            paths.ensure_dirs()
            path = os.path.join(paths.SCREENS_DIR, "last.jpg")
            with open(path, "wb") as f:
                f.write(base64.b64decode(b64))
        except Exception:
            path = None
        return b64, path
    return None, None


def _screen_and_record():
    """M4 — قراءة الشاشة وتسجيل قدرات التطبيق الحالي (مرة لكل تغيّر)"""
    scr = phone.screen()
    try:
        app_registry.record_capabilities(phone.LAST_ACTIVE_PACKAGE, scr)
    except Exception:
        pass
    return scr


def _screen_texts(screen):
    """M7A — مجموعة نصوص الشاشة (للتحقق من تغيّرها بعد كل خطوة)"""
    from matcher import normalize
    texts = set()
    for node in (screen or {}).get("ui_tree", []) or (screen or {}).get("nodes", []):
        for key in ("text", "desc"):
            t = node.get(key)
            if t:
                texts.add(normalize(str(t)))
    return texts


def _screen_context_answer(ctx):
    """
    الميزة 4 — جواب عربي منطوق لسؤال «شنو على الشاشة؟» — دالة نقية.
    يذكر التطبيق الحالي، الأزرار القابلة للنقر، حقول الكتابة، والنصوص الظاهرة.
    """
    if not (ctx or {}).get("ok"):
        return "تعذر قراءة الشاشة الآن."
    app = ctx.get("app_label") or ctx.get("app") or "غير معروف"
    parts = ["أنت الآن في {}".format(app)]
    if ctx.get("clickable"):
        parts.append("أزرار يمكنك الضغط عليها: " + "، ".join(ctx["clickable"][:8]))
    if ctx.get("writable"):
        parts.append("حقول كتابة: " + "، ".join(ctx["writable"][:5]))
    if ctx.get("visible_text"):
        shown = ctx["visible_text"][:10]
        extra = "" if len(ctx["visible_text"]) <= 10 else "، و{} نصاً آخر".format(
            len(ctx["visible_text"]) - 10)
        parts.append("نصوص ظاهرة: " + "، ".join(shown) + extra)
    if not ctx.get("clickable") and not ctx.get("visible_text"):
        parts.append("لا نصوص مقروءة — ربما صورة أو لعبة تحتاج الرؤية.")
    return ". ".join(parts)


def get_screen_context():
    """
    الميزة 4 — سياق الشاشة الكامل: التطبيق الحالي (الحزمة والاسم الظاهر)
    + كل عنصر قابل للنقر/الكتابة + النصوص الظاهرة — من شجرة العناصر فقط
    (قاعدة السرعة رقم 1: بلا أي لقطة صورة).
    """
    scr = phone.screen()
    if not scr.get("ok"):
        return {"ok": False, "error": scr.get("error", "تعذر قراءة الشاشة")}
    tree = scr.get("ui_tree") or scr.get("nodes") or []
    clickable, writable, texts = [], [], []
    for node in tree:
        label = str(node.get("text") or node.get("desc") or "").strip()
        if node.get("editable"):
            writable.append(label or str(node.get("res") or "حقل كتابة"))
        elif node.get("clickable") and label:
            clickable.append(label)
        if label and label not in texts:
            texts.append(label)
    return {
        "ok": True,
        "app": scr.get("active_package") or scr.get("app") or "",
        "app_label": scr.get("app_label") or "",
        "activity": scr.get("activity", ""),
        "clickable": clickable[:20],
        "writable": writable[:10],
        "visible_text": texts[:24],
        "count": scr.get("count", 0),
    }


def _layer_status():
    """حالة جاهزية الطبقات الخمس — تعرض بـ: python eiko.py --layers"""
    learning.init()
    try:
        n_cry = len(learning.crystallized_skill_names())
    except Exception:
        n_cry = 0
    try:
        with learning._conn() as c:
            n_tasks = c.execute("SELECT COUNT(*) FROM tasks WHERE success=1").fetchone()[0]
    except Exception:
        n_tasks = 0
    text_ok, text_why = local_models.available("text")
    vision_ok, vision_why = local_models.available("vision")
    cloud_flag = bool(security.CONFIG.get("cloud_vision", False))
    cloud_key = bool(os.environ.get("GEMINI_API_KEY", ""))
    try:
        tree_ok = phone.ping().get("ok", False)
        tree_why = "" if tree_ok else "تطبيق إيكو غير متصل"
    except Exception:
        tree_ok, tree_why = False, "تطبيق إيكو غير متصل"
    return [
        ("0", "مهارة متبلورة (v2 — 0 نموذج)", n_cry > 0,
         "{} مهارة متبلورة تنفَّذ في < 50ms".format(n_cry)),
        ("أ", "مهمة محفوظة", True, "{} مهمة ناجحة محفوظة".format(n_tasks)),
        ("ب", "شجرة العناصر + بحث نصي", tree_ok, tree_why),
        ("ج", "نصي محلي Qwen2.5-1.5B", text_ok, text_why),
        ("د", "رؤية سحابية Gemini", cloud_flag and cloud_key,
         "" if cloud_flag and cloud_key else
         "مطفأة افتراضياً (cloud_vision في config.json" +
         (" + مفتاح GEMINI_API_KEY" if cloud_flag else "") + ")"),
        ("هـ", "رؤية محلية Qwen2-VL-2B", vision_ok, vision_why),
    ]


# ================= حلقة الطبقات النموذجية (ج/د/هـ) =================

def _llm_loop(task, think_fn, wants_image, verbose=False, confirm_fn=None, verify_fn=None):
    """
    حلقة Observe → Think → Act → Verify لأي طبقة نموذج (ج/د/هـ).
    think_fn(screen, image, history) → قرار {"action","args","reason"}
    wants_image: الطبقات البصرية (د/هـ) تلتقط لقطة محجوبة الحساس كل خطوة.
    M7A: تحقق بعد كل خطوة (تغيّر الشاشة) + تلميح إعادة المحاولة بأسلوب مختلف
    بعد فشل نفس الإجراء مرتين + فحص إشارة الإلغاء بين الخطوات.
    """
    executed = []
    history = []
    done_info = None
    image = (None, None)
    max_steps = int(security.CONFIG.get("max_steps", 12))
    prev_texts = None
    last_ok = False
    action_fails = {}

    for step in range(1, max_steps + 1):
        # مراقبة: شجرة العناصر أولاً — الصورة فقط للطبقات البصرية
        try:
            screen = phone.screen()
        except Exception as e:
            print("تعذر الاتصال بالتطبيق: {}".format(e))
            break
        if not screen.get("ok"):
            print("تعذر قراءة الشاشة: " + str(screen.get("error")))
            break

        # M7A — تحقق بعد كل خطوة: الخطوة السابقة الناجحة يجب أن تغيّر الشاشة
        if prev_texts is not None and last_ok:
            texts = _screen_texts(screen)
            if texts == prev_texts:
                history.append(
                    "تحذير: الخطوة السابقة نُفّذت لكنها لم تغيّر الشاشة — "
                    "جرب أسلوباً آخر أو عنصراً مختلفاً تماماً.")
                if verbose:
                    print("    (تحقق) الخطوة السابقة لم تغير الشاشة — سيجرب أسلوباً آخر")
        prev_texts = _screen_texts(screen)

        # M7A — إلغاء الأمر عند أول إشارة
        if cancel_mod.requested():
            cancel_mod.clear()
            print("أُلغي الأمر بطلبك — توقفت عند الخطوة {}.".format(step))
            break

        if wants_image and image[0] is None:
            image = _capture_masked()

        # تفكير — v2 12.2: ضغط السياق ثلاثي المستويات قبل كل نداء للنموذج
        try:
            compressed_hist = planner.compress_context("\n".join(history[-8:]))
        except Exception:
            compressed_hist = "\n".join(history[-8:])
        try:
            d = think_fn(screen, image, compressed_hist)
        except Exception as e:
            print("خطأ من النموذج: " + str(e))
            break
        action = d.get("action", "")
        args = d.get("args") or {}
        print("[خطوة {}] {} {} — {}".format(
            step, action, json.dumps(args, ensure_ascii=False), d.get("reason", "")))

        if action == "done":
            done_info = args
            break

        # تنفيذ
        if action == "screenshot":
            image = _capture_masked()
            history.append("خطوة {}: التقطت صورة (محجوبة الحساس) وستُرفق في الخطوة التالية".format(step))
            continue

        res = _execute(action, args, confirm_fn)
        executed.append({"action": action, "args": args})
        last_ok = bool(res.get("ok"))
        if last_ok:
            history.append("خطوة {}: {} {} → نجاح".format(
                step, action, json.dumps(args, ensure_ascii=False)))
        else:
            history.append("خطوة {}: {} {} → فشل: {}".format(
                step, action, json.dumps(args, ensure_ascii=False), res.get("error")))
            # M7A — فشل نفس الإجراء مرتين → أمر صريح للنموذج بتغيير الأسلوب
            action_fails[action] = action_fails.get(action, 0) + 1
            if action_fails[action] >= 2:
                history.append(
                    "تحذير: فشل إجراء «{}» مرتين — لا تعده ثالثة؛ جرب أسلوباً مختلفاً "
                    "تماماً (زر آخر، تمرير، أو done).".format(action))
        if verbose:
            print("    النتيجة: " + ("نجاح" if last_ok else "فشل: " + str(res.get("error"))))
        # تحديث الصورة للطبقات البصرية بعد كل إجراء
        if wants_image:
            image = (None, None)

    # التحقق النهائي — من الشجرة أو من النموذج
    success = None
    summary = ""
    if done_info is not None:
        success = bool(done_info.get("success", False))
        summary = str(done_info.get("detail", ""))
    if verify_fn is not None:
        try:
            final_screen = phone.screen()
            if final_screen.get("ok"):
                v = verify_fn(task, final_screen)
                success = v.get("success", success)
                summary = v.get("summary", "") or summary
        except Exception as e:
            if verbose:
                print("تعذر التحقق النهائي: " + str(e))
    if success is None:
        success = False
        summary = summary or "انتهت الخطوات دون تأكيد الإنجاز"
    return bool(success), executed, summary or ("تم التنفيذ" if success else "لم يكتمل التنفيذ")


# ================= المهمة الكاملة — سلّم الطبقات =================

def run_task(task, use_replay=True, verbose=False, confirm_fn=None):
    """
    M7B — غلاف السياق حول المهمة: يفك الأسماء البديلة قبل التنفيذ، يسجل
    النتيجة والملخص في آخر الأوامر (خمسة)، وحدّث نسبة نجاح التطبيق.
    """
    # M7B — أسماء المستخدم البديلة: «أمي» → الرقم/جهة الاتصال قبل أي فهم
    aliases = security.CONFIG.get("user_aliases", {})
    if aliases:
        resolved = context_mod.resolve_aliases(task, aliases)
        if resolved != task:
            print("الأسماء البديلة: " + resolved)
            task = resolved

    # v2 القسم 9.2 — تفضيل الأداة من الحقائق الدلالية («أرسل لأحمد» → واتساب)
    try:
        import memory_layers
        preferred = memory_layers.prefer_channel(task)
        if preferred != task:
            print("من الحقائق الدلالية: " + preferred)
            task = preferred
    except ImportError:
        pass
    except Exception:
        pass

    # M7B — تسجيل الأمر في السياق (آخر ٥) قبل التنفيذ
    context_mod.record_command(task, success=None)

    # v2 القسم 8.3 — قبل كل مهمة: طبّق اقتراحات الانعكاس المتكررة تلقائياً
    try:
        _applied = learning.auto_apply_reflections()
        for _a in _applied:
            print("انعكاس: " + _a)
    except Exception:
        pass

    result = _run_task(task, use_replay=use_replay, verbose=verbose, confirm_fn=confirm_fn)
    try:
        context_mod.finish_command(task, result.get("summary", ""), result.get("success"))
        context_mod.record_app_run(phone.LAST_ACTIVE_PACKAGE, result.get("success"))
    except Exception:
        pass
    # v2 القسم 7.2 — تجريد المهمة إلى مهارة (عدّادات/تبلور/عزل) بعد كل تنفيذ
    try:
        learning.observe_task(task, result)
    except Exception:
        pass
    # v2 القسم 9 — الذاكرة العرضية (تُفعّل عند توفر memory_layers)
    try:
        import memory_layers
        memory_layers.record_episode(task, result, context={"layer": result.get("layer", "")})
        # 9.2 — استخلاص الحقائق بعد النجاح + مسح الذاكرة العاملة بعد كل مهمة
        memory_layers.extract_facts(task, result)
        memory_layers.wm_purge()
    except ImportError:
        pass
    except Exception:
        pass
    return result


def _run_task(task, use_replay=True, verbose=False, confirm_fn=None):
    started = time.time()
    print()
    print("=" * 48)
    print("المهمة: " + task)
    print("=" * 48)

    # v2 القسم 12.1 — قرار التوجيه قبل البدء (يُعرض ويُسجَّل سببه)
    try:
        import router
        _route = router.decide(task)
        print("التوجيه: المستوى {} — {}".format(_route["level"], _route["reason"]))
    except Exception:
        pass

    # M6 — توضيح نقص المعطيات: «أرسل رسالة» بلا مستلم → نسأل ثم نكمل الأمر بالجواب
    question = planner.clarify(task)
    if question:
        answered = _clarify_ask(question, task)
        if not answered:
            return {"success": False, "summary": "لم يكتمل التوضيح — أعد الأمر كاملاً"}
        task = answered
        print("المهمة بعد التوضيح: " + task)

    # M7A — مهمة جديدة: نبدأ بإلغاء نظيف (لا إشارة قديمة تقتل المهمة الجديدة)
    cancel_mod.clear()

    # الميزة 7 — حلقة الانعكاس: دروس من فشل مشابه تُعرض قبل البدء
    # (تُمرر لاحقاً لـ planner.plan كتلميحات — أنظر أدناه)
    try:
        _reflection_suggestions = learning.get_reflection_suggestions(task)
    except Exception:
        _reflection_suggestions = []
    if _reflection_suggestions:
        print("من دروس الفشل السابقة:")
        for _s in _reflection_suggestions[:3]:
            print("  ⚠ " + _s)

    # (0) الفحص الأمني لنص الأمر
    decision, reason = security.check_command(task)
    if decision == "deny":
        print("مرفوض: " + reason)
        return {"success": False, "summary": "مرفوض أمنياً: " + reason}
    if decision == "ask":
        # v2 القسم 13.1 — بوابة الموافقة الصريحة: سؤال واحد لكل نطاق جديد
        # («تسمح لي أتصل بأحمد؟»)، وبعد 3 موافقات يصبح تصريحاً دائماً.
        allowed = _consent_gate(task, reason, confirm_fn)
        if not allowed:
            print("ألغيت المهمة قبل البدء.")
            return {"success": False, "summary": "ألغاها المستخدم (رفض النطاق)"}

    max_steps = int(security.CONFIG.get("max_steps", 12))
    sim_threshold = float(security.CONFIG.get("replay_similarity", 0.85))
    screen_size = None
    last_app = ""
    apps_list = []

    # ============ v2 المستوى 0 — مهارة متبلورة (0 نموذج — الهدف < 50ms) ============
    # القسم 7.4: crystallized skill تنفَّذ مباشرة بلا أي استدعاء نموذج
    if use_replay:
        fast = _skill_fast_path(task, confirm_fn=confirm_fn, verbose=verbose)
        if fast is not None:
            return fast

    # ============ (أ) مطابقة مهمة محفوظة — الهدف < 50ms ============
    if use_replay:
        t_a = time.time()
        match, ratio = learning.find_similar(task, sim_threshold)
        if match:
            print("ذاكرة: مهمة مشابهة (تشابه {:.0%}{}) — «{}»".format(
                ratio, " موثوقة" if match.get("trusted") else "", match["command"]))
            print("إعادة الخطوات المحفوظة فوراً بدون أي نموذج...")
            ok, executed, failures = executor.run_saved(
                match, lambda a, b: _execute(a, b, confirm_fn),
                _screen_and_record, verbose=verbose,
            )
            ms_a = (time.time() - t_a) * 1000
            learning.record_run(match["id"], ok)
            performance.log_run(task, "أ", ms_a, ok, len(executed),
                                "موثوقة" if match.get("trusted") else "")
            if ok:
                print("النتيجة: نجاح — إعادة فورية من الذاكرة ({:.0f}ms)".format(ms_a))
                pattern_detector.observe(executed)
                _promote_and_suggest()
                return {"success": True, "summary": "إعادة فورية من الذاكرة",
                        "steps": executed, "layer": "أ"}
            print("فشلت إعادة المهمة المحفوظة — ننتقل للطبقة (ب). " +
                  "; ".join(failures[:2]))
        else:
            # لا نسجل للسجل سوى محاولات التنفيذ الفعلية —
            # كي يبقى تقرير «% المهام المحلولة في كل طبقة» صادقاً
            print("(أ) لا مهمة محفوظة تشبه هذا الأمر — ننتقل للطبقة (ب).")

    # شاشة وتطبيقات للطبقات التالية
    try:
        screen = phone.screen()
        screen_size = screen.get("size") if screen.get("ok") else None
        last_app = screen.get("active_package") or screen.get("app", "")
    except Exception:
        screen = {}
    try:
        res_apps = phone.apps()
        if res_apps.get("ok"):
            apps_list = res_apps.get("apps", [])
    except Exception:
        pass

    # M4 — سجل التطبيقات: تحديث (كل 24 ساعة أو عند تغيّر إصدار) + إثراء الأسماء البديلة
    try:
        app_registry.refresh(apps_list)
        apps_list = app_registry.enrich(apps_list)
    except Exception:
        pass

    # M4 — غموض اسم التطبيق (تطابقان متقاربان): اسأل «أيهما تقصد؟» قبل التخطيط
    proceed, filtered_apps = _resolve_open_apps(task, apps_list, confirm_fn)
    if not proceed:
        return {"success": False, "summary": "لم يُحدد التطبيق — أعد الأمر باسم أوضح"}
    if filtered_apps is not None:
        apps_list = filtered_apps

    # ============ M7C/M7D — فهم النوايا السريع (قراءة الشاشة والأدوات المحلية) ============
    try:
        _intents = planner.parse_steps(task)
    except Exception:
        _intents = []

    # ============ M7D — الأدوات المساعدة المحلية (بلا تطبيق أندرويد) ============
    if helpers.is_helper(task) or (
            _intents and _intents[0].get("intent") == "open"
            and helpers.looks_like_url(_intents[0].get("value", ""))):
        answer = helpers.handle(task, confirm=(confirm_fn or security.confirm))
        if answer:
            print(answer)
            voice.speak(answer)
            return {"success": True, "summary": answer, "layer": "أداة محلية"}

    # ============ v2 القسم 10 — أدوات الجهاز المباشرة (المستوى 0/1 بلا نموذج) ============
    try:
        import tools.registry as _tools_reg
        _tool, _tool_args = _tools_reg.match_command(task)
    except Exception:
        _tool, _tool_args = None, None
    if _tool is not None:
        from tools.base import run_tool
        print("(أداة) {} {}".format(_tool.name,
                                    json.dumps(_tool_args or {}, ensure_ascii=False)))
        res = run_tool(_tool, _tool_args or {}, confirm_fn=confirm_fn, task_text=task)
        summary = res.get("detail") or res.get("error", "") or "انتهى"
        print(summary)
        voice.speak(summary)
        return {"success": bool(res.get("ok")), "summary": summary,
                "layer": "أداة", "tool": _tool.name}

    # ============ M7C — قراءة الشاشة صوتاً (شجرة العناصر — بلا أي نموذج) ============
    if len(_intents) == 1 and _intents[0].get("intent") == "read_screen":
        if security.is_protected(phone.LAST_ACTIVE_PACKAGE):
            print("مرفوض أمنياً: لا أقرأ شاشة تطبيق محروس صوتاً.")
            voice.speak("لا أقرأ شاشة التطبيقات المحروسة صوتاً.")
            return {"success": False, "summary": "رفضت قراءة شاشة تطبيق محروس", "layer": "قراءة"}
        summary = planner.summarize_screen(phone.screen())
        print(summary)
        voice.speak(summary)
        return {"success": True, "summary": summary, "layer": "قراءة"}

    # ============ M7E — قراءة الإشعارات (قارئ إشعارات التطبيق) ============
    if len(_intents) == 1 and _intents[0].get("intent") == "read_notifications":
        answer = helpers.notifications_text(limit=10, is_protected=security.is_protected)
        print(answer)
        voice.speak(answer)
        return {"success": True, "summary": answer, "layer": "إشعارات"}

    # ============ الميزة 4 — «شنو على الشاشة؟» (سياق الشاشة الكامل) ============
    if _intents and all(s.get("intent") == "screen_context" for s in _intents):
        ctx = get_screen_context()
        answer = _screen_context_answer(ctx)
        print(answer)
        voice.speak(answer)
        return {"success": bool(ctx.get("ok")), "summary": answer, "layer": "قراءة"}

    # ============ الجزء 4 — مهارة واتساب (إرسال/فتح/قراءة — تأكيد إلزامي) ============
    # أمر إرسال: حدود إرسال → مطابقة المستلم (سؤال عند الغموض) → قراءة النص
    # حرفياً في التأكيد → رابط wa.me الرسمي → زر الإرسال متعدد اللغات → تحقق.
    try:
        t_wa = time.time()
        wa_result = whatsapp.handle(task, phone=phone, confirm_fn=confirm_fn,
                                    is_protected_fn=security.is_protected, verbose=verbose)
        if wa_result is not None:
            ms_wa = (time.time() - t_wa) * 1000
            performance.log_run(task, "واتساب", ms_wa, wa_result.get("success", False),
                                1, "مهارة واتساب")
            print(wa_result.get("summary", ""))
            voice.speak(wa_result.get("summary", ""))
            return wa_result
    except Exception as e:
        print("مهارة واتساب: خطأ غير متوقع: {}".format(e))
        voice.speak("تعذر تنفيذ أمر واتساب.")
        return {"success": False, "summary": "خطأ في مهارة واتساب", "layer": "واتساب"}

    # ============ الميزة 2 — الروابط العميقة (اتصال/واتساب/رسائل/مشاركة/رابط) ============
    # مسار محلي بالكامل قبل شجرة العناصر: الاتصال والرسائل والمشاركة لا تحتاج
    # فهم شاشة أصلاً — تمر من الرمز (X-Eiko-Token) كأي طلب آخر ولا يخرج رقم من الهاتف.
    try:
        import deep_links
    except ImportError:
        deep_links = None  # الوحدة غير موجودة بعد — نتجاوز الطبقة بأمان
    if deep_links is not None:
        try:
            dl_result = deep_links.handle(task, phone=phone, confirm_fn=confirm_fn,
                                         verbose=verbose)
        except Exception as e:
            print("الروابط العميقة: خطأ غير متوقع: {}".format(e))
            dl_result = None
        if dl_result is not None:
            print(dl_result.get("summary", ""))
            voice.speak(dl_result.get("summary", ""))
            return dl_result

    # ============ (ب) شجرة العناصر + بحث نصي — الهدف 50-200ms ============
    t_b = time.time()
    # الميزة 7 — تلميحات الانعكاس (دروس الفشل السابقة) تُمرر للتخطيط أيضاً
    # (حماية توافق: نسخة planner قديمة بلا وسيط hints → نداء بلا تلميحات)
    try:
        steps = planner.plan(task, screen, apps_list, hints=_reflection_suggestions)
    except TypeError:
        steps = planner.plan(task, screen, apps_list)
    if steps:
        # M6 — التحقق من الخطة (JSON مهيكل) قبل التنفيذ: إجراءات معروفة ووسائط كاملة
        valid, errors = planner.validate_plan(steps)
        if not valid:
            print("(ب) الخطة غير صالحة قبل التنفيذ — " + "؛ ".join(errors[:3]))
            steps = None
    if steps:
        print("(ب) فهمت الأمر من شجرة العناصر — تنفيذ فوري بلا نموذج:")
        for s in steps:
            print("    → {} {}".format(s["action"], json.dumps(s.get("args", {}), ensure_ascii=False)))
        ok, executed, failures = executor.run_steps(
            steps, lambda a, b: _execute(a, b, confirm_fn),
            _screen_and_record, verbose=verbose,
        )
        ms_b = (time.time() - t_b) * 1000
        performance.log_run(task, "ب", ms_b, ok, len(executed))
        if ok:
            print("النتيجة: نجاح من شجرة العناصر ({:.0f}ms)".format(ms_b))
            learning.save(task, executed, True, last_app, screen_size)
            print("ذاكرة: حُفظت المهمة ({} خطوة) — المرة القادمة فورية.".format(len(executed)))
            pattern_detector.observe(executed)
            _promote_and_suggest()
            return {"success": True, "summary": "من شجرة العناصر مباشرة",
                    "steps": executed, "layer": "ب"}
        print("(ب) عجزت القواعد عن إتمام المهمة — ننتقل للطبقة (ج). " +
              "; ".join(failures[:2]))
        # M6 — فشلت مهمة فرعية: «أكمل أم أوقف؟» قبل الانتقال للطبقات الأعلى
        if failures:
            keep_going = _ask_continue(failures, confirm_fn)
            if not keep_going:
                performance.log_run(task, "ب", ms_b, False, len(executed),
                                    "أوقفها المستخدم بعد فشل خطوة")
                _record_failure(task, "فشل خطوة: " + "; ".join(failures[:1]))
                return {"success": False, "summary": "أوقفتها بعد فشل خطوة: " + "; ".join(failures[:1])}
            print("(ب) نواصل المحاولة بالطبقات الأعلى...")
    else:
        print("(ب) لم تفهم قواعد النص هذا الأمر — ننتقل للطبقة (ج).")

    # ============ (ج) نموذج نصي محلي — الهدف 1-2 ثانية ============
    text_ok, text_why = local_models.available("text")
    if text_ok:
        print("(ج) شغّلت النموذج النصي المحلي (llama.cpp)...")
        t_c = time.time()
        try:
            ok, executed, summary = _llm_loop(
                task,
                lambda scr, img, hist: local_models.think_local(task, scr, hist, kind="text"),
                wants_image=False, verbose=verbose, confirm_fn=confirm_fn,
            )
        except Exception as e:
            ok, executed, summary = False, [], str(e)
        ms_c = (time.time() - t_c) * 1000
        performance.log_run(task, "ج", ms_c, ok, len(executed))
        if ok:
            print("النتيجة: نجاح من النموذج المحلي ({:.0f}ms)".format(ms_c))
            learning.save(task, executed, True, last_app, screen_size)
            pattern_detector.observe(executed)
            _promote_and_suggest()
            return {"success": True, "summary": summary, "steps": executed, "layer": "ج"}
        print("(ج) لم ينجز النموذج المحلي المهمة.")
    else:
        print("(ج) طبقة النموذج النصي غير متاحة — {}".format(text_why))

    # ============ (د) رؤية سحابية — فقط إذا لزم (مطفأة افتراضياً) ============
    cloud_on = bool(security.CONFIG.get("cloud_vision", False))
    cloud_key = bool(os.environ.get("GEMINI_API_KEY", ""))
    if cloud_on and cloud_key:
        note = "استنفدت خيارات شجرة العناصر والنموذج النصي — سبب استخدام الصورة"
        print("(د) {}: لقطة محجوبة الحساس تُرسل للرؤية السحابية.".format(note))
        apps_line = _apps_line()
        t_d = time.time()
        try:
            ok, executed, summary = _llm_loop(
                task,
                lambda scr, img, hist: brain.think(
                    task, scr, history=hist,
                    image_path=(img[1] if img and img[1] else None),
                    apps_line=apps_line),
                wants_image=True, verbose=verbose, confirm_fn=confirm_fn,
                verify_fn=lambda t, s: brain.verify(t, s),
            )
        except Exception as e:
            ok, executed, summary = False, [], str(e)
        ms_d = (time.time() - t_d) * 1000
        performance.log_run(task, "د", ms_d, ok, len(executed), note)
        if ok:
            print("النتيجة: نجاح من الرؤية السحابية ({:.0f}ms)".format(ms_d))
            learning.save(task, executed, True, last_app, screen_size)
            pattern_detector.observe(executed)
            _promote_and_suggest()
            return {"success": True, "summary": summary, "steps": executed, "layer": "د"}
        print("(د) لم تنجح الرؤية السحابية.")
    elif cloud_on and not cloud_key:
        print("(د) cloud_vision مفعّل لكن مفتاح GEMINI_API_KEY غير موجود — تتخطى الطبقة.")
    else:
        print("(د) الرؤية السحابية مطفأة افتراضياً — بلا أي اتصال خارجي في مسار التشغيل.")

    # ============ (هـ) رؤية محلية — فقط بدون إنترنت ============
    vision_ok, vision_why = local_models.available("vision")
    if vision_ok:
        print("(هـ) شغّلت نموذج الرؤية المحلي (بلا إنترنت) — لقطة محجوبة الحساس.")
        t_e = time.time()
        try:
            ok, executed, summary = _llm_loop(
                task,
                lambda scr, img, hist: local_models.think_local(
                    task, scr, hist, kind="vision",
                    image_b64=(img[0] if img and img[0] else None)),
                wants_image=True, verbose=verbose, confirm_fn=confirm_fn,
            )
        except Exception as e:
            ok, executed, summary = False, [], str(e)
        ms_e = (time.time() - t_e) * 1000
        performance.log_run(task, "هـ", ms_e, ok, len(executed),
                            "بلا إنترنت — رؤية محلية بعد استنفاد الشجرة")
        if ok:
            print("النتيجة: نجاح من الرؤية المحلية ({:.0f}ms)".format(ms_e))
            learning.save(task, executed, True, last_app, screen_size)
            pattern_detector.observe(executed)
            _promote_and_suggest()
            return {"success": True, "summary": summary, "steps": executed, "layer": "هـ"}
        print("(هـ) لم ينجز نموذج الرؤية المحلية المهمة.")
    else:
        print("(هـ) طبقة الرؤية المحلية غير متاحة — {}".format(vision_why))

    # ============ لم تنجح أي طبقة → اطلب تعليم المهمة (الخطوة 4) ============
    ms_total = (time.time() - started) * 1000
    performance.log_run(task, "-", ms_total, False, 0, "لم تنجح أي طبقة — يحتاج تعليماً")
    print("-" * 48)
    print("لم أعرف تنفيذ هذه المهمة بعد — علّمني إياها (وضع العرض):")
    print("  python train.py demo \"" + task + "\"")
    _record_failure(task, "لم تنجح أي طبقة — يحتاج تعليماً")
    return {"success": False, "summary": "لم تنجح أي طبقة — علّمني المهمة", "steps": []}


def _clarify_ask(question, task):
    """M6 — سؤال توضيحي صوتي (أو نصي) ودمج الجواب في الأمر"""
    print("توضيح: " + question)
    voice.speak(question)
    answer = ""
    try:
        answer = voice.listen_once(timeout=30) or ""
    except Exception:
        pass
    if not answer:
        try:
            answer = input("الجواب: ").strip()
        except Exception:
            return None
    if not answer:
        return None
    return task + " " + answer


def _ask_continue(failures, confirm_fn=None):
    """
    M6 — فشلت مهمة فرعية: «أكمل أم أوقف؟»
    يرجع True للمضي (نكمل بالطبقات الأعلى) و False للإيقاف.
    """
    question = "فشلت خطوة: {} — أكمل المحاولة أم أوقف المهمة؟".format(
        (failures[0] if failures else "خطوة")[:60])
    print(question)
    voice.speak("فشلت خطوة من المهمة. أكمل أم أوقف؟")
    if confirm_fn is not None:
        return bool(confirm_fn(question))
    return bool(security.confirm(question))


def _resolve_open_apps(task, apps_list, confirm_fn=None):
    """
    M4 — كشف الغموض في أسماء التطبيقات قبل التنفيذ:
    إن طابق الأمر تطبيقين متقاربين (مثل «نت») نسأل «أيهما تقصد؟» ونستمع
    للجواب، ثم نستبعد المنافس من القائمة حتى تنجح مطابقة الطبقة (ب).
    يرجع (المضي؟, قائمة_مفلترة_أو_None).
    """
    try:
        intents = planner.parse_steps(task)
    except Exception:
        return True, None
    for step in intents:
        if step.get("intent") != "open" or not step.get("value"):
            continue
        pkg, ambiguity = app_registry.resolve(step["value"], apps_list)
        if pkg is None and ambiguity:
            chosen = _ask_which_app(ambiguity, confirm_fn)
            if not chosen:
                return False, None
            losers = [c.get("package") for c in ambiguity if c.get("package") != chosen.get("package")]
            filtered = [a for a in apps_list if a.get("package") not in losers]
            return True, filtered
    return True, None


def _ask_which_app(candidates, confirm_fn=None):
    """M4 — سؤال صوتي «أيهما تقصد؟» والاستماع للاختيار (أو إدخال نصي)"""
    names = [str(c.get("app") or c.get("package")) for c in candidates]
    question = "أيهما تقصد؟ {} أو {}. قل اسم أحدهما".format(names[0], names[1])
    print(question)
    voice.speak(question)
    answer = ""
    try:
        answer = voice.listen_once(timeout=30) or ""
    except Exception:
        pass
    if not answer:
        try:
            answer = input("أجب باسم التطبيق ({} أو {}): ".format(names[0], names[1])).strip()
        except Exception:
            return None
    from matcher import normalize, similarity
    nans = normalize(answer)
    best, best_score = None, 0.0
    for c in candidates:
        name = str(c.get("app") or c.get("package"))
        score = max(similarity(nans, normalize(name)),
                    similarity(nans, str(c.get("package", ""))))
        if score > best_score:
            best, best_score = c, score
    if best is not None and best_score >= 0.4:
        print("الاختيار: {}".format(best.get("app") or best.get("package")))
        return best
    print("لم أعرف اختيارك — أعد الأمر باسم أوضح.")
    voice.speak("لم أعرف اختيارك. أعد الأمر باسم أوضح.")
    return None


def _promote_and_suggest():
    """ترقية المهام الموثوقة + عرض اقتراح تكرار التسلسل إن آن وقته"""
    promoted = pattern_detector.promote_trusted()
    for cmd in promoted:
        print("موثوقة: «{}» نجحت >95% بعد 10 مرات — تُنفَّذ دائماً من الذاكرة.".format(cmd))


def _skill_fast_path(task, confirm_fn=None, verbose=False):
    """
    v2 القسم 7.4 — المستوى 0: مهارة متبلورة (success_rate >= 0.90 و >= 5):
    تنفيذ برنامجها الوكيلي فوراً بلا أي نموذج (0 token) — الهدف < 50ms،
    وتُسجَّل بطبقة «متبلورة» (layer: crystallized_skill في performance.log).
    يرجع dict نتيجة أو None (ليست متبلورة/فشلت وطلبت مسار الشجرة).
    """
    try:
        name, parameters = learning.abstract_skill(task)
    except Exception:
        return None
    if not name:
        return None
    skill = learning.find_skill(name, parameters)
    if not skill or not skill.get("crystallized"):
        return None
    t0 = time.time()
    try:
        program = json.loads(skill.get("execution_program") or "{}")
    except Exception:
        return None
    ok, executed, summary, wants_tree = executor.run_program(
        program, parameters, lambda a, b: _execute(a, b, confirm_fn),
        verbose=verbose, delay_between=0.0)
    ms = (time.time() - t0) * 1000
    learning.record_skill_result(skill["skill_id"], ok)
    performance.log_run(task, "متبلورة", ms, ok, len(executed),
                        "layer: crystallized_skill")
    if verbose or ok:
        print("مستوى 0: مهارة متبلورة «{}» — {} ({:.0f}ms)".format(
            name, "نجاح" if ok else "فشل", ms))
    if wants_tree and not ok:
        # البرنامج طلب المسار البديل (شجرة العناصر) — دع الطبقات تكمل
        return None
    return {"success": ok, "summary": summary, "layer": "متبلورة",
            "steps": executed, "skill": name}


def _consent_gate(task, reason, confirm_fn=None):
    """
    v2 13.1 — بوابة موافقة النطاق للأوامر الحساسة (ask):
    اشتقاق النطاق (call:أحمد) → إن كان نوعاً حساساً: سؤال واحد لكل نطاق يُسجل
    في consents و3 موافقات تمنح تصريحاً دائماً. النطاق غير القابل للتجريد يبقى
    على السلوك القديم (سؤال كل مرة) — لا تخطٍّ للفحص الأمني أبداً.
    """
    try:
        import consent
        scope = consent.scope_for(task)
        kind = scope.split(":", 1)[0] if ":" in scope else ""
        if kind and consent.is_sensitive(kind):
            return consent.check(kind, scope=scope, confirm_fn=confirm_fn,
                                 prompt_extra=reason)
    except ImportError:
        pass
    except Exception:
        pass
    if confirm_fn is not None:
        return bool(confirm_fn(reason))
    return bool(security.confirm(reason))


def _record_failure(task, reason=""):
    """
    تتبع الإخفاق (الخطوة 3 — failure_learner) + الميزة 7 — سجل انعكاس:
    فشل مهمة → سبب → إصلاح مقترح، يُسترجع لاحقاً عند أمر مشابه قبل التخطيط.
    """
    try:
        from training import failure_learner
        if failure_learner.record_failure(task):
            print("فشلت هذه المهمة 3 مرات — آن وقت تعليمها بوضع العرض:")
            print("  python train.py demo \"" + task + "\"")
    except Exception:
        pass
    # v2 القسم 8 — انعكاس موسع: تصنيف السبب + إصلاح مقترح + ربط المهارة
    try:
        learning.record_reflection(task, failure_reason=reason, failed_step="")
    except Exception:
        try:
            learning.add_reflection(
                task,
                failure_reason=(reason or "لم تنجح أي طبقة").strip() or "لم تنجح أي طبقة",
                suggested_fix="علّم المهمة بوضع العرض: python train.py demo",
            )
        except Exception:
            pass


# ================= وضع الاستماع الصوتي (M1) =================

def listen_mode(use_replay=True, verbose=False, wake=True):
    """
    وضع الاستماع (M1 — البنية الجديدة):
    - الحلقة داخل voice.listen_loop: تهدئة متزايدة بين النوافذ الفارغة
      (لا «وميض ميكروفون») + توجيه اللغة عبر المحرك المضبوط في config.
    - كلمة التنبيه «يا إيكو» ثم الأمر — قل «توقف» للإنهاء.
    """
    if wake:
        print("وضع الاستماع الصوتي. انادي: «يا إيكو» ثم أمرك مباشرة.")
        print("محرك التعرف: " + asr.asr_config().get("engine", "termux"))
        voice.speak("إيكو جاهز. قل: يا إيكو، ثم أمرك.")
    else:
        print("وضع الاستماع الصوتي (بدون كلمة تنبيه) — كل كلامك أمر.")
        voice.speak("إيكو جاهز. تكلم بأمرك بعد نافذة الصوت.")

    def _handle(text):
        try:
            result = run_task(
                text,
                use_replay=use_replay,
                verbose=verbose,
                confirm_fn=_voice_confirm,
            )
            voice.speak(result.get("summary", "انتهى"))
            voice.notify("{}: {}".format(text, result.get("summary", "")))
        except KeyboardInterrupt:
            return False  # إيقاف الجلسة
        return None

    try:
        voice.listen_loop(wake=wake, handle_command=_handle)
    except KeyboardInterrupt:
        pass
    voice.speak("تم الإيقاف. إلى اللقاء.")


def _voice_confirm(question):
    """تأكيد صوتي: ينطق السؤال ويستمع لنعم/لا"""
    voice.speak("تنبيه أمني: " + question + ". قل نعم للموافقة أو لا للرفض.")
    answer = voice.listen_once() or ""
    print("   جوابك الصوتي: " + answer)
    return any(w in answer for w in ("نعم", "ايوه", "ايه", "اوكي", "أوكي", "اوك"))


# ================= قياس محركات التعرف (--asr-test — M1) =================

# عبارات قياس افتراضية من الاستخدام الحقيقي: عربية/إنجليزية/مختلطة
ASR_TEST_PHRASES = [
    "افتح الكاميرا",
    "افتح واتساب",
    "شغل الأغاني",
    "open youtube",
    "افتح settings ثم شغل البلوتوث",
]


def run_asr_test(n=5, engine_names=None):
    """
    قياس الدقة والزمن لكل محرك متاح على أوامرك الحقيقية:
    لكل عبارة: انطقها ثم اكتب ما قلته — والدرجة بالتشابه المعطّل (تطبيع عربي).
    النتائج تُخزن في data/asr_test.json — و engine:auto يختار الأفضل منها.
    """
    phrases = ASR_TEST_PHRASES[:max(1, int(n))]
    available = []
    for name, ok, why in asr.engines_status():
        if engine_names and name not in engine_names:
            continue
        if ok:
            available.append([e for e in asr.engines() if e.name == name][0])
        else:
            print("  ({}) غير متاح — {}".format(name, why))
    if not available:
        print("لا محرك صوت متاح للقياس — ثبّت Termux:API أولاً.")
        return
    print("قياس {} محرك على {} عبارة. لكل عبارة: انطقها، ثم اكتب ما قلته للمقارنة.".format(
        len(available), len(phrases)))
    results = {}
    for eng in available:
        print("\nمحرك «{}» — ابدأ:".format(eng.name))
        for phrase in phrases:
            try:
                input("اضغط Enter ثم انطق: «{}» — ".format(phrase))
            except EOFError:
                break
            t0 = time.time()
            heard = eng.transcribe(timeout=90)
            ms = int((time.time() - t0) * 1000)
            print("   سمعت: {!r} ({}ms)".format(heard, ms))
            try:
                truth = input("   ما قلته فعلاً (Enter = تخطي): ").strip()
            except EOFError:
                truth = ""
            if not truth:
                continue
            s = asr.score(heard, truth)
            results.setdefault(eng.name, []).append({
                "phrase": phrase, "truth": truth, "heard": heard,
                "similarity": round(s, 3), "ms": ms,
            })
            print("   التشابه: {:.0%}".format(s))
    summary = {}
    for name, runs in results.items():
        summary[name] = {
            "n": len(runs),
            "accuracy": round(sum(r["similarity"] for r in runs) / len(runs), 3),
            "latency_ms": int(sum(r["ms"] for r in runs) / len(runs)),
        }
    asr.save_results(summary)
    print("\n" + "=" * 56)
    print("النتيجة (الدقة أولاً ثم الزمن):")
    for name, r in sorted(summary.items(), key=lambda kv: (-kv[1]["accuracy"], kv[1]["latency_ms"])):
        print("  {:<10} دقة {:.0%}   متوسط زمن {}ms   ({} عبارة)".format(
            name, r["accuracy"], r["latency_ms"], r["n"]))
    best = asr.pick_best(summary)
    if best:
        print("\nالتوصية: «{}» — للتثبيت الدائم في config.json: "
              '"asr": {"engine": "{}"}"'.format(best, best))
        print("أو مؤقتاً لهذه الجلسة: python eiko.py --listen --asr-engine {}".format(best))


# ================= الوكيل الدائم (M2) =================

def daemon_mode():
    """
    M2 — عملية الوكيل الدائم: يستقبل الأوامر من تطبيق إيكو عبر نقطة النهاية
    الموحدة الموثقة (POST /wake-command على 127.0.0.1:8090 برمز الإقران)
    وينفذها وينطق النتيجة — ويُرجع ملخص التنفيذ للوكيل ليّرد به على أوضاع await.
    المشرف eiko-daemon.sh (بدأه --daemon-start) يمسك قفل الإيقاظ والإشعار
    المثبت مع زر الإيقاف وإعادة التشغيل التلقائية.
    """
    learning.init()
    print("إيكو (M2) — الوكيل الدائم. الإيقاف: python eiko.py --daemon-stop أو زر الإشعار.")

    def _on_command(text):
        print("أمر وارد: " + text)
        # M7A — إلغاء الأمر الجاري: يُرى عند أقرب خطوة تنفيذ
        if cancel_mod.is_cancel_text(text):
            cancel_mod.touch()
            print("إشارة إلغاء — سيتوقف عند أقرب خطوة.")
            voice.speak("سأوقف الأمر الحالي عند أقرب خطوة.")
            voice.notify("إلغاء: سيتوقف الأمر الحالي عند أقرب خطوة")
            return "سأوقف الأمر الحالي عند أقرب خطوة"
        pct = daemon.battery_pct()
        speak_ok = not daemon.voice_paused(
            pct, threshold=int(security.CONFIG.get("voice_battery_min", 15)))
        try:
            result = run_task(text, confirm_fn=_voice_confirm)
        except Exception as e:
            print("خطأ في تنفيذ الأمر الوارد: {}".format(e))
            return "تعذر تنفيذ الأمر: {}".format(e)
        summary = result.get("summary", "انتهى")
        if speak_ok:
            voice.speak(summary)
        else:
            print("(الصوت مكتوم مؤقتاً — بطارية منخفضة، والنتيجة في الإشعار)")
        voice.notify("{}: {}".format(text, summary))
        return summary

    port = int(security.CONFIG.get("daemon_port", 8090))
    daemon.run_daemon(_on_command, port=port)


def daemon_start():
    """M2 — بدء المشرف في الخلفية (بلا فتح نافذة Termux)"""
    here = os.path.dirname(os.path.abspath(__file__))
    script = os.path.join(here, "eiko-daemon.sh")
    if not os.path.exists(script):
        print("سكربت المشرف غير موجود: " + script)
        return
    st = daemon.read_status()
    pid = st.get("pid")
    if pid and daemon.pid_alive(pid):
        print("الوكيل الدائم يعمل أصلاً (PID {}) — راجع: --daemon-status".format(pid))
        return
    # إصلاح (الجزء 3): مقبض devnull لم يُغلق أبداً — تسريب ملف صغير في كل بدء
    with open(os.devnull, "wb") as devnull:
        subprocess.Popen(["bash", script], cwd=here, stdin=devnull,
                        stdout=devnull, stderr=devnull, start_new_session=True)
    print("انطلق المشرف — انتظار نبضات الوكيل (حتى 12 ثانية)...")
    for _ in range(12):
        time.sleep(1)
        st = daemon.read_status()
        pid = st.get("pid")
        if pid and daemon.pid_alive(pid):
            print("الوكيل الدائم يعمل (PID {}) على 127.0.0.1:{}".format(pid, st.get("port")))
            print("الإشعار المثبت «إيكو يعمل في الخلفية» في شريط الإشعارات.")
            print("الإيقاف: python eiko.py --daemon-stop أو زر «إيقاف إيكو» في الإشعار.")
            return
    print("لم تظهر نبضات — راجع السجل: ~/eiko-daemon.log")


def daemon_stop():
    """M2 — إيقاف الوكيل الدائم (ملف التوقف + إشارات نظيفة للمشرف والوكيل)"""
    daemon.touch_stop()
    sent = []
    try:
        with open(daemon.PID_FILE, "r", encoding="utf-8") as f:
            spid = f.read().strip()
        if spid and daemon.pid_alive(spid):
            os.kill(int(spid), signal.SIGTERM)
            sent.append("المشرف")
    except Exception:
        pass
    st = daemon.read_status()
    pid = st.get("pid")
    if pid and daemon.pid_alive(pid):
        try:
            os.kill(int(pid), signal.SIGTERM)
            sent.append("الوكيل")
        except Exception:
            pass
    if sent:
        print("أرسلت أمر الإيقاف إلى: " + " و".join(sent))
    else:
        print("لم يكن الوكيل يعمل — مسح ملفات الحالة فقط.")
    for _ in range(8):
        time.sleep(1)
        st = daemon.read_status()
        pid = st.get("pid")
        if not (pid and daemon.pid_alive(pid)):
            print("أُوقف الوكيل الدائم — قفل الإيقاظ والإشعار زالا.")
            return
    print("ما زال حياً — أعد المحاولة (python eiko.py --daemon-stop).")


def daemon_status_print():
    """M2 — تقرير حالة الوكيل الدائم"""
    st = daemon.read_status()
    pid = st.get("pid")
    alive = bool(pid and daemon.pid_alive(pid))
    print("الوكيل الدائم (M2): " + ("يعمل" if alive else "متوقف"))
    if pid:
        print("  PID: {} | نقطة النهاية: 127.0.0.1:{}".format(pid, st.get("port")))
    if st.get("started_at"):
        print("  بدأ في: " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st["started_at"])))
    if st.get("battery_pct") is not None:
        line = "  البطارية: {}%".format(st["battery_pct"])
        if st.get("voice_paused"):
            line += " (الصوت مكتوم — أقل من {}%)".format(security.CONFIG.get("voice_battery_min", 15))
        print(line)
    print("  اتصال تطبيق إيكو: " + ("متصل" if st.get("app_connected") else "غير متصل"))
    print("  أوامر منفذة: {}".format(st.get("commands_done", 0)))
    if st.get("ts"):
        print("  آخر نبضة: " + time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(st["ts"])))
    if alive:
        pct = daemon.battery_pct()
        if pct is not None:
            print("  البطارية الآن: {}%".format(pct))


def wake_test():
    """M3 — تقرير حالة كلمة التنبيه في التطبيق (GET /wake عبر بوابة الرمز)"""
    res = phone.wake_status()
    if not res.get("ok") and res.get("error"):
        print("تعذر الوصول لتطبيق إيكو: " + str(res.get("error")))
        print("فعّل خدمة التحكم أولاً: الإعدادات ← إمكانية الوصول ← إيكو ← تشغيل.")
        return
    running = bool(res.get("running"))
    model_ok = bool(res.get("model_ok"))
    print("كلمة التنبيه (M3): " + ("تعمل الآن" if running else "متوقفة"))
    print("  المحرك: {} | النموذج: {}".format(res.get("engine"),
                                       "موجود" if model_ok else "مفقود — استورده من زر الشاشة الرئيسية"))
    print("  الكلمات: {}".format("، ".join(res.get("phrases", []))))
    print("  مرات السماع: {} | أوامر مسلّمة للوكيل: {}".format(
        res.get("hits", 0), res.get("commands_sent", 0)))
    if res.get("battery_pct") is not None:
        line = "  البطارية: {}%".format(res.get("battery_pct"))
        if res.get("battery_low"):
            line += " — كلمة التنبيه معطلة مؤقتاً (أقل من 15%)"
        print(line)
    if res.get("paused_reason") == "phone_call":
        print("  متوقفة مؤقتاً: مكالمة هاتفية (لا تسمع مكالمتك)")
    if res.get("last_error"):
        print("  آخر خطأ: " + str(res.get("last_error")))
    if not running:
        print("للتشغيل: افتح تطبيق إيكو ← زر «تفعيل كلمة التنبيه» (يطلب الميكروفون مرة واحدة).")
    if running and not model_ok:
        print("النموذج مفقود: زر «استيراد نموذج كلمة التنبيه» ثم أعد التفعيل.")


def wake_calibrate():
    """M3 — معايرة حد السكون من أرضية الضجيج (POST /wake calibrate)"""
    res = phone.wake_control("calibrate")
    if res.get("ok"):
        print("المعايرة تمت: أرضية الضجيج RMS={} → حد السكون الجديد RMS={}".format(
            res.get("noise_rms"), res.get("new_silence_rms")))
        print("قل «يا إيكو» ثم أمرك — سنقطع التسجيل بعد 1.5 ثانية سكون على هذا الحد.")
    else:
        print("تعذرت المعايرة: " + str(res.get("error")) +
              " — يجب أن تكون خدمة كلمة التنبيه مشغّلة (شغّلها من زر الشاشة الرئيسية أولاً).")


def apps_status_print():
    """M4 — ملخص سجل التطبيقات (M7B: مع نسب نجاح الأوامر داخلها)"""
    st = app_registry.summary()
    print("سجل التطبيقات (M4): {} تطبيقاً".format(st.get("total", 0)))
    for cat, n in (st.get("categories") or {}).items():
        print("  {:<12} {}".format(cat, n))
    prot = st.get("protected", [])
    if prot:
        print("المحروسة (تأكيد إلزامي للفتح + لا لقطات/كتابة داخلها): " + "، ".join(prot))
    else:
        print("المحروسة: لا شيء (البنوك تُكتشف تلقائياً عند تحديث السجل)")
    try:
        stats = context_mod.app_stats()
        if stats:
            print("نسب نجاح الأوامر داخل التطبيقات:")
            for pkg, s in sorted(stats.items(), key=lambda kv: -kv[1].get("runs", 0))[:5]:
                runs = int(s.get("runs", 0)) or 1
                ok = int(s.get("ok", 0))
                print("  {}: {:.0%} من {} أمراً".format(pkg, ok / float(runs), runs))
    except Exception:
        pass
    try:
        from training import trajectory_db
        print("مسارات تحتاج مراجعة (تحديث تطبيق): {}".format(
            trajectory_db.stats().get("needs_review", 0)))
    except Exception:
        pass
    print("لتحديث فوري: python eiko.py --apps-refresh")


# ================= المحادثة النصية =================

def interactive_mode(use_replay=True, verbose=False):
    print("محادثة نصية. اكتب أمراً بالعربية، أو «خروج» للإنهاء.")
    while True:
        try:
            task = input("\nأمر> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not task:
            continue
        if task in ("خروج", "توقف", "انهاء"):
            break
        run_task(task, use_replay=use_replay, verbose=verbose)


# ================= نقطة البداية =================

def main():
    parser = argparse.ArgumentParser(
        description="إيكو — مساعد هاتفك الذكي: تحكم صوتي ونصي بسلّم طبقات سريع"
    )
    parser.add_argument("task", nargs="?", help="المهمة نصاً مثل: افتح إنستغرام")
    parser.add_argument("--listen", action="store_true", help="وضع الاستماع الصوتي (يا إيكو + الأمر)")
    parser.add_argument("--no-wake", action="store_true", help="بلا كلمة تنبيه: كل كلامك أمر (مع --listen)")
    parser.add_argument("--interactive", "-i", action="store_true", help="محادثة نصية سطر بسطر")
    parser.add_argument("--no-replay", action="store_true", help="تجاهل الذاكرة المحفوظة")
    parser.add_argument("--verbose", "-v", action="store_true", help="عرض تفاصيل كل خطوة")
    parser.add_argument("--stats", action="store_true", help="إحصائيات الذاكرة ثم خروج")
    parser.add_argument("--layers", action="store_true", help="حالة الطبقات الخمس ثم خروج")
    parser.add_argument("--report", type=int, nargs="?", const=7, metavar="أيام",
                        help="تقرير الأداء (افتراضياً آخر 7 أيام)")
    parser.add_argument("--pair-token", metavar="الرمز", dest="pair_token",
                        help="إقران الوكيل بتطبيق إيكو: انسخ الرمز من شاشة التطبيق ثم نفّذ هذا مرة واحدة")
    parser.add_argument("--connect", action="store_true", dest="connect",
                        help="الميزة 1 — الإقران من .env (EIKO_TOKEN) ثم تحقق فوري يطبع «✅ إيكو جاهز»")
    parser.add_argument("--asr-engine", metavar="المحرك", dest="asr_engine",
                        choices=["termux", "vosk", "whisper", "auto"],
                        help="محرك التعرف للصوت لهذه الجلسة: termux|vosk|whisper|auto (مع --listen)")
    parser.add_argument("--asr-status", action="store_true", dest="asr_status",
                        help="حالة محركات التعرف (جاهزية كل محرك وأسبابه) ثم خروج")
    parser.add_argument("--stt-probe", action="store_true", dest="stt_probe",
                        help="اكتشاف دعم -l في termux-speech-to-text وطباعة الأمر النهائي")
    parser.add_argument("--asr-test", type=int, nargs="?", const=5, metavar="عدد", dest="asr_test",
                        help="قياس محركات التعرف على أوامرك الحقيقية: دقة + زمن (M1)")
    parser.add_argument("--daemon", action="store_true",
                        help="(M2) تشغيل الوكيل الدائم في المقدمة (يستعمله المشرف)")
    parser.add_argument("--daemon-start", action="store_true", dest="daemon_start",
                        help="(M2) بدء الوكيل الدائم في الخلفية: قفل إيقاظ + إشعار مثبت + إعادة تشغيل تلقائية")
    parser.add_argument("--daemon-stop", action="store_true", dest="daemon_stop",
                        help="(M2) إيقاف الوكيل الدائم")
    parser.add_argument("--daemon-status", action="store_true", dest="daemon_status",
                        help="(M2) حالة الوكيل الدائم: نبضات، بطارية، اتصال التطبيق")
    parser.add_argument("--wake-test", action="store_true", dest="wake_test",
                        help="(M3) فحص خدمة كلمة التنبيه «يا إيكو» في التطبيق")
    parser.add_argument("--wake-calibrate", action="store_true", dest="wake_calibrate",
                        help="(M3) معايرة حد السكون من أرضية ضجيجك — لتحديد متى ينقطع تسجيل الأمر")
    parser.add_argument("--apps-status", action="store_true", dest="apps_status",
                        help="(M4) ملخص سجل التطبيقات: الفئات، المحروسة، مسارات تحتاج مراجعة")
    parser.add_argument("--apps-refresh", action="store_true", dest="apps_refresh",
                        help="(M4) تحديث سجل التطبيقات فوراً من الهاتف")
    parser.add_argument("--cancel", action="store_true", dest="cancel_cmd",
                        help="(M7A) إلغاء الأمر الجاري — يتوقف عند أقرب خطوة")
    parser.add_argument("--quarantined", action="store_true", dest="quarantined_cmd",
                        help="v2 — المهارات المعزولة (فشلت 3 مرات بعد الانعكاس) وقابلة لإعادة التفعيل")
    parser.add_argument("--unquarantine", type=int, metavar="skill_id", dest="unquarantine_id",
                        help="v2 — إعادة تفعيل مهارة معزولة بعد المراجعة: --unquarantine 3")
    parser.add_argument("--tools", action="store_true", dest="tools_cmd",
                        help="v2 — قائمة أدوات الجهاز المتاحة للنموذج المحلي (طبقة الأدوات)")
    parser.add_argument("--patterns", nargs="*", dest="patterns_args",
                        metavar="أمر",
                        help="v2 — الأنماط: بلا وسائط=قائمة، أو: enable|disable|auto <id> "
                             "أو add \"17:00\" \"اقترح الاتصال بأحمد\" أو schedule \"07:30\" \"افتح الطقس\"")
    parser.add_argument("--consents", action="store_true", dest="consents_cmd",
                        help="v2 — قرارات الموافقة الصريحة المسجلة (التصاريح الدائمة)")
    args = parser.parse_args()

    learning.init()

    # M1 — محرك الصوت: تجاوز مؤقت لهذه الجلسة (قبل أي استخدام للصوت)
    if args.asr_engine:
        security.CONFIG.setdefault("asr", {})["engine"] = args.asr_engine
        print("محرك التعرف لهذه الجلسة: " + args.asr_engine)

    # M1 — حالة محركات التعرف
    if args.asr_status:
        print("محركات التعرف على الكلام:")
        for name, ok, why in asr.engines_status():
            print("  {:<10} [{}] {}".format(name, "جاهز" if ok else "غير متاح", why))
        cfg_engine = asr.asr_config().get("engine", "termux")
        print("المضبوط في config.json: {}".format(cfg_engine))
        summary = asr.load_results()
        for name, r in summary.items():
            print("  آخر قياس {}: دقة {:.0%} — زمن {}ms ({} عبارة)".format(
                name, r.get("accuracy", 0), r.get("latency_ms", 0), r.get("n", 0)))
        return

    # M1 — اكتشاف دعم -l في محرك termux (يطبع النتيجة واللغة المستخدمة)
    if args.stt_probe:
        supported = asr.probe_stt_flags(force=True)
        print("termux-speech-to-text يدعم تحديد اللغة (-l): " + ("نعم" if supported else "لا"))
        print("الأمر النهائي المستخدم: " + " ".join(asr.termux_command()))
        if not supported:
            print("بدائل: ثبّت «termux_language_args» يدوياً في config إن عرفت وسائط ثنائيك،")
            print("أو استخدم محرك vosk/whisper (انظر README — قسم الصوت).")
        return

    # M1 — قياس المحركات على أوامرك الحقيقية
    if args.asr_test is not None:
        run_asr_test(n=args.asr_test)
        return

    # M2 — إدارة الوكيل الدائم
    if args.daemon_start:
        daemon_start()
        return
    if args.daemon_stop:
        daemon_stop()
        return
    if args.daemon_status:
        daemon_status_print()
        return
    if args.daemon:
        daemon_mode()
        return

    # M3 — كلمة التنبيه داخل التطبيق
    if args.wake_test:
        wake_test()
        return
    if args.wake_calibrate:
        wake_calibrate()
        return

    # M4 — سجل التطبيقات
    if args.apps_status:
        apps_status_print()
        return
    if args.apps_refresh:
        st = app_registry.refresh(force=True)
        print("حدّثت السجل: {} تطبيقاً ({} محدثاً، {} تغيّر إصداره)".format(
            st.get("total", 0), st.get("updated", 0), st.get("version_changed", 0)))
        return

    # M7A — إلغاء الأمر الجاري
    if args.cancel_cmd:
        cancel_mod.touch()
        print("إشارة إلغاء مُرسلة — الأمر الجاري سيتوقف عند أقرب خطوة.")
        print("(لو لم يكن شيء جارياً فستُمسح الإشارة تلقائياً عند المهمة القادمة)")
        return

    # v2 القسم 13.3 — المهارات المعزولة
    if args.quarantined_cmd:
        quar = learning.quarantined_skills()
        if not quar:
            print("لا مهارات معزولة — كل شيء يعمل.")
        else:
            print("المهارات المعزولة (لا تُستدعى تلقائياً):")
            for s in quar:
                print("  #{} {} — نجاح {} / فشل {} (معدل {:.0%})".format(
                    s["skill_id"], s["name"], s["success_count"], s["fail_count"],
                    s["success_rate"] or 0.0))
            print("لإعادة تفعيل مهارة: python eiko.py --unquarantine <skill_id>")
        return

    if args.unquarantine_id is not None:
        learning.unquarantine(args.unquarantine_id)
        print("أُعيد تفعيل المهارة #{} — عداداتها صُفّرت والتبلور يُفحص مجدداً عند النجاح.".format(
            args.unquarantine_id))
        return

    # v2 القسم 10 — أدوات الجهاز
    if args.tools_cmd:
        try:
            import tools.registry as _reg
            available = _reg.get_tools()
            if not available:
                print("لا أدوات مسجلة.")
            else:
                print("أدوات الجهاز المتاحة (طبقة الأدوات):")
                for t in available:
                    print("  {:<18} {}".format(t.name, t.description))
        except ImportError:
            print("طبقة الأدوات غير مثبتة بعد (termux/tools/).")
        return

    # v2 القسم 11 — أنماط الاستباقية
    if args.patterns_args is not None:
        try:
            import proactive
        except ImportError:
            print("وحدة الاستباقية غير مثبتة بعد (termux/proactive.py).")
            return
        parts = list(args.patterns_args or [])
        if not parts:
            proactive.print_patterns()
            return
        sub = parts[0]
        if sub in ("enable", "disable", "auto") and len(parts) >= 2:
            pid = int(parts[1])
            if sub == "enable":
                proactive.set_enabled(pid, True)
                print("فُعّل النمط #{}.".format(pid))
            elif sub == "disable":
                proactive.set_enabled(pid, False)
                print("عُطّل النمط #{}.".format(pid))
            else:
                proactive.set_auto(pid, True)
                print("النمط #{} صار تنفيذاً تلقائياً (بعد قبولك 3 مرات).".format(pid))
        elif sub == "add" and len(parts) >= 3:
            # add "17:00" "اقترح الاتصال بأحمد"
            proactive.add_pattern("time_based", {"time": parts[1]}, {"suggest": parts[2]})
            print("أُضيف نمط زمني {} → {}".format(parts[1], parts[2]))
        elif sub == "schedule" and len(parts) >= 3:
            # schedule "07:30" "افتح الطقس"
            proactive.add_scheduled_action(parts[1], {"command": parts[2]})
            print("جُدول إجراء {} → {}".format(parts[1], parts[2]))
        else:
            print("استعمال: --patterns [enable|disable|auto <id> | add HH:MM نص | "
                  "schedule HH:MM أمر]")
        return

    # v2 القسم 13.1 — قرارات الموافقة الصريحة
    if args.consents_cmd:
        try:
            import consent
            rows = consent.consents_list()
            st = consent.stats()
            print("الموافقات: {} قراراً ({} مقبولاً، {} تصريحاً دائماً)".format(
                st["total"], st["granted"], st["permanent"]))
            for r in rows[:20]:
                state = "دائم" if r["granted"] and not r["expires_at"] else (
                    "مقبول" if r["granted"] else "مرفوض")
                print("  [{}] {} — {}".format(state, r["scope"], r["tool_name"]))
        except ImportError:
            print("وحدة الموافقة غير مثبتة بعد (termux/consent.py).")
        return

    # الميزة 1 — الإقران من .env: الأمر الكامل المنسوخ من التطبيق ينتهي بهذه
    # الخطوة، فتُقرأ EIKO_TOKEN وتُخزن ثم يُتحقق من التطبيق فورياً.
    if args.connect:
        connect_from_env()
        return

    # الإقران مع التطبيق (الوحدة 0): يخزن الرمز في ~/eiko/secrets.json (خارج git)
    # ثم يتحقق فوراً أن التطبيق يقبله.
    if args.pair_token:
        secrets_store.set_key("control_token", args.pair_token.strip())
        print("حُفظ رمز الإقران في: " + secrets_store.path())
        print("(الملف خارج المستودع ومدرج في .gitignore — لا يدخل git أبداً.)")
        res = phone.ping()
        if res.get("ok"):
            print("تحقق ناجح: التطبيق يقبل الرمز — الإقران مكتمل.")
        elif res.get("auth_required"):
            print("الرمز مخزن لكن التطبيق يرفضه — تأكد أنك نسخت الرمز الصحيح من الشاشة.")
        else:
            print("حُفظ الرمز لكن تطبيق إيكو غير متصل الآن — سيُستخدم تلقائياً عند التشغيل.")
        return

    if args.stats:
        print(json.dumps(learning.stats(), ensure_ascii=False, indent=2))
        return

    if args.layers:
        print("حالة طبقات إيكو:")
        for code, name, ok, why in _layer_status():
            print("  ({}) {:<28} [{}] {}".format(
                code, name, "جاهزة" if ok else "غير متاحة", why))
        # v2 12.1 — مستويات التوجيه (router)
        try:
            import router
            print("توجيه النماذج (router):")
            for lvl, name, ok, why in router.levels_status():
                print("  (م{}) {:<28} [{}] {}".format(
                    lvl, name, "جاهز" if ok else "معطّل", why))
        except Exception:
            pass
        return

    if args.report is not None:
        performance.report(days=args.report)
        # M8 — أقسام إضافية: كلمة التنبيه/الوكيل الدائم/محركات الصوت/التطبيقات
        wake = None
        try:
            res = phone.wake_status()
            if res.get("ok") or "running" in res:
                wake = res
        except Exception:
            pass
        asr_results = None
        try:
            asr_results = asr.load_results() or None
        except Exception:
            pass
        daemon_status = None
        try:
            st = daemon.read_status()
            daemon_status = st if st.get("pid") else None
        except Exception:
            pass
        apps = None
        try:
            apps = app_registry.summary()
        except Exception:
            pass
        app_stats = None
        try:
            app_stats = context_mod.app_stats() or None
        except Exception:
            pass
        print()
        for line in performance.extended_report_lines(
                wake=wake, asr_results=asr_results,
                daemon_status=daemon_status, apps=apps, app_stats=app_stats):
            print(line)
        return

    # M7D — أدوات محلية (بطارية/وقت/شبكة/تذكير/رسائل) تعمل حتى بلا تطبيق أندرويد
    if args.task and helpers.is_helper(args.task):
        answer = helpers.handle(args.task, confirm=security.confirm)
        if answer:
            print(answer)
            voice.speak(answer)
        return

    if not _wait_phone_ready():
        sys.exit(1)

    try:
        if args.listen:
            listen_mode(use_replay=not args.no_replay, verbose=args.verbose,
                        wake=not args.no_wake)
        elif args.interactive:
            interactive_mode(use_replay=not args.no_replay, verbose=args.verbose)
        elif args.task:
            run_task(args.task, use_replay=not args.no_replay, verbose=args.verbose)
        else:
            parser.print_help()
    except KeyboardInterrupt:
        print("\nتم الإيقاف.")


if __name__ == "__main__":
    main()
