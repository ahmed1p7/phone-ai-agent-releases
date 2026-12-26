# -*- coding: utf-8 -*-
"""
وضع العرض / التسجيل بالتعليم (الخطوة 3 — recorder.py):
    python train.py demo <task_name>

كيف يعمل للمبتدئ:
- تكتب خطوة (أمر عربي قصير مثل «افتح واتساب») فينفذها إيكو فوراً
  بأسرع طبقة يقدر عليها (قواعد النص + شجرة العناصر).
- تُسجَّل الخطوة كما نُفِّذت فعلاً (بالإجراء والإحداثيات النسبية).
- في النهاية تُحفظ المهمة كاملة في قاعدتين:
    1) trajectories.db — مسارات التدريب (للتدريب المكثف).
    2) tasks.db       — ذاكرة إيكو (لتُنفَّذ فوراً <50ms من الطبقة أ).
- اكتب «حفظ» لإنهاء التسجيل، أو «تجاهل» لإلغائه.
"""
import time

import learning
import phone
import planner
import executor
import paths
from training import trajectory_db
from training import failure_learner

try:
    input_fn = raw_input  # python2 (لن يحدث)
except NameError:
    input_fn = input


def demo(task_name, verbose=False):
    """جلسة تعليم مهمة واحدة خطوة خطوة"""
    if not task_name:
        print("الاستخدام: python train.py demo <task_name>")
        return False

    print("=" * 52)
    print("وضع العرض — تعليم إيكو مهمة: «{}»".format(task_name))
    print("=" * 52)
    print("اكتب كل خطوة كأمر عربي قصير فينفذها إيكو الآن أمامك.")
    print("أوامر الجلسة:  حفظ = إنهاء وحفظ المهمة | تجاهل = إلغاء كل شيء")
    print()

    steps = []
    seq = 0
    while True:
        try:
            line = input_fn("خطوة {}> ".format(seq + 1)).strip()
        except (EOFError, KeyboardInterrupt):
            print("\nأُلغيت الجلسة.")
            return False
        if not line:
            continue
        if line in ("تجاهل", "الغاء", "إلغاء", "cancel"):
            print("أُلغيت الجلسة دون حفظ.")
            return False
        if line in ("حفظ", "انهاء", "إنهاء", "save"):
            break

        # نفّذ الخطوة بأسرع طريق: قواعد + شجرة عناصر (لا نماذج في التدريب الأساسي)
        try:
            screen = phone.screen()
            apps_res = phone.apps()
            apps = apps_res.get("apps", []) if apps_res.get("ok") else []
        except Exception as e:
            print("  تعذر الاتصال بتطبيق إيكو: {}".format(e))
            continue

        planned = planner.plan(line, screen, apps)
        if not planned:
            print("  لم أفهم هذه الخطوة — صغها بصيغة بسيطة:")
            print("  (افتح X / اضغط X / اكتب X / مرر لأسفل / ارجع / الرئيسية)")
            continue

        ok, executed, failures = executor.run_steps(
            planned, phone.do, lambda: phone.screen(), verbose=verbose,
        )
        if not ok:
            print("  فشلت الخطوة ({}). لا تُسجَّل — حاول صياغة أدق.".format(
                "; ".join(failures[:1])))
            continue
        for st in executed:
            st["note"] = line
        steps.extend(executed)
        seq = len(steps)
        print("  ✓ نُفِّذت ({} إجراء) وسُجِّلت.".format(len(executed)))

    if not steps:
        print("لم تُسجل أي خطوة — لم تُحفظ مهمة.")
        return False

    # حفظ المسار في قاعدة التدريب + ذاكرة إيكو (الطبقة أ فوراً)
    try:
        screen = phone.screen()
        size = screen.get("size") if screen.get("ok") else None
        app = (screen.get("active_package") or screen.get("app", "")) if screen.get("ok") else ""
    except Exception:
        size, app = None, ""

    trajectory_db.save_trajectory(task_name, steps, source="demo", success=True)
    learning.save(task_name, steps, True, app, size)
    failure_learner.reset(task_name)
    print()
    print("حُفظت المهمة «{}» بـ {} خطوة.".format(task_name, len(steps)))
    print("من الآن: python eiko.py \"{}\" تُنفَّذ فوراً من الذاكرة (< 50ms).".format(task_name))
    print("لصقلها بالتكرار: python train.py intensive --task \"{}\"".format(task_name))
    return True
