# -*- coding: utf-8 -*-
"""
v2 القسم 11.4 — عامل الجدولة (scheduler_worker):
ينفذ scheduled_actions بصيغة 'HH:MM' اليومية أو 'كل N دقيقة' عبر حلقة خفيفة
(قرار تصميمي موثق: بدل مكتبة schedule/APScheduler — قيد «لا مكتبات ثقيلة» —
نستخدم فحصاً كل 30 ثانية مع threading بسيط داخل daemon).

تشغيل مستقل: python scheduler_worker.py
"""
import time

import proactive


def _run(command):
    try:
        import eiko
        result = eiko.run_task(command)
        return bool((result or {}).get("success"))
    except Exception as e:
        print("الجدولة: تعذر تنفيذ «{}»: {}".format(command, e))
        return False


def run_loop(interval_seconds=30):
    print("عامل الجدولة يعمل (فحص كل {} ثانية).".format(interval_seconds))
    while True:
        try:
            for s in proactive.due_scheduled_actions():
                command = (s.get("program") or {}).get("command", "")
                if command:
                    print("مجدول الآن: " + command)
                    _run(command)
                    proactive.mark_run(s["action_id"])
        except Exception as e:
            print("خطأ في دورة الجدولة: {}".format(e))
        time.sleep(interval_seconds)


def main():
    run_loop()


if __name__ == "__main__":
    main()
