# -*- coding: utf-8 -*-
"""
المتدرب المكثف (الخطوة 3 — intensive_trainer.py):
    python train.py intensive             → كل المسارات
    python train.py intensive --n 10      → عدد مرات الإعادة (افتراضي 10)
    python train.py intensive --task "اسم"

يعيد تشغيل كل مهمة N مرات ويقيس نجاحها خطوة خطوة:
- نسبة نجاح المسار = عدد المحاولات التي أتمت كل خطواتها بنجاح.
- نجاح > 95% بعد 10 مرات → ترقية المهمة إلى «موثوقة» في ذاكرة إيكو
  (تُنفَّذ دائماً من الطبقة أ بلا أي نموذج).
- فشل 3 مرات متتالية → اقتراح إعادة التعليم بوضع العرض.
"""
import argparse
import time

import executor
import learning
import phone
import performance
from training import trajectory_db
from training import failure_learner


def _run_once(task_name, actions, verbose=False):
    """إعادة تشغيل مسار مرة واحدة مع التحقق من كل خطوة (الخطوة 5)"""
    try:
        ok, executed, failures = executor.run_saved(
            {"actions": actions}, phone.do,
            lambda: phone.screen(), verbose=verbose,
        )
    except Exception as e:
        return False, ["استثناء: {}".format(e)]
    return ok, failures


def run_intensive(n=10, task_filter=None, verbose=False, pause_s=1.0):
    """
    التدريب المكثف على المسارات المحفوظة.
    يرجع قائمة نتائج [{task, runs, ok_runs, rate, trusted}].
    """
    trajectories = trajectory_db.list_trajectories()
    if task_filter:
        trajectories = [t for t in trajectories if task_filter in t["task_name"]]

    if not trajectories:
        print("لا توجد مسارات للتدريب. علّم مهمة أولاً: python train.py demo <اسم>")
        return []

    print("=" * 56)
    print("التدريب المكثف: {} مسار × {} مرة".format(len(trajectories), n))
    print("=" * 56)

    results = []
    for traj in trajectories:
        name = traj["task_name"]
        actions = trajectory_db.get_actions(traj["id"])
        if not actions:
            continue

        ok_runs = 0
        fails_in_row = 0
        print("\nالمهمة: «{}» ({} خطوة)".format(name, len(actions)))
        t0 = time.time()
        for run in range(1, n + 1):
            ok, failures = _run_once(name, actions, verbose=verbose and run == 1)
            trajectory_db.record_run(traj["id"], ok)
            tid = _task_id(name)
            if tid:
                learning.record_run(tid, ok)
            if ok:
                ok_runs += 1
                fails_in_row = 0
                print("  محاولة {}/{}: ✓ نجاح".format(run, n))
            else:
                fails_in_row += 1
                print("  محاولة {}/{}: ✗ فشل — {}".format(
                    run, n, "; ".join(failures[:1])))
                # فشل 3 مرات متتالية → اقترح إعادة التعليم وتوقف هذا المسار
                if fails_in_row >= 3:
                    if failure_learner.record_failure(name):
                        print("  فشلت 3 مرات متتالية — أعد تعليمها:")
                        print("    python train.py demo \"{}\"".format(name))
                    break
            time.sleep(pause_s)

        rate = ok_runs / n
        ms = (time.time() - t0) * 1000 / n
        trusted = False
        if ok_runs >= 1 and rate > 0.95 and n >= 10:
            learning.set_trusted(name, True)
            trusted = True
            print("  → رُقِّيت «{}» إلى مهمة موثوقة (نجاح {:.0%} بعد {} مرة).".format(
                name, rate, n))
        performance.log_run(name, "أ", ms, rate > 0.5, len(actions),
                            "تدريب مكثف {}/{}".format(ok_runs, n))
        results.append({
            "task": name, "runs": n, "ok_runs": ok_runs,
            "rate": round(rate, 2), "trusted": trusted,
        })

    print()
    print("=" * 56)
    print("خلاصة التدريب:")
    for r in results:
        print("  «{}»: نجاح {}/{} ({:.0%}){}".format(
            r["task"], r["ok_runs"], r["runs"], r["rate"],
            " — موثوقة" if r["trusted"] else ""))
    print("=" * 56)
    return results


def _task_id(command):
    """معرف المهمة في ذاكرة إيكو (إن حُفظت هناك)"""
    from matcher.normalize import normalize
    try:
        with learning._conn() as c:
            row = c.execute(
                "SELECT id FROM tasks WHERE command = ?", (normalize(command),)
            ).fetchone()
        return row[0] if row else None
    except Exception:
        return None
