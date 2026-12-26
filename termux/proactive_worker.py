# -*- coding: utf-8 -*-
"""
v2 القسم 11.3 — عامل الاستباقية (proactive_worker):
يفحص الأنماط المفعّلة كل دقيقة (تُشغَّل كخيط داخل daemon عند features.proactivity):
- عند تحقق شرط زمني → اقترح على المستخدم (صوتياً + إشعار)، أو نفّذ مباشرة
  إذا كان auto_execute (بعد 3 قبولات وموافقة صريحة على الترقية).
- محفزات حدثية: يراقب الإشعارات الجديدة من تطبيق إيكو ويطابق أسماء المرسلين.
- يكتشف أنماطاً زمنية جديدة كل 30 دقيقة من الذاكرة العرضية (معطّلة افتراضياً
  حتى يفعّلها المستخدم من --patterns enable).
قابل للتعطيل من config.json: features.proactivity = false
"""
import time

import proactive


def _voice_say(text):
    try:
        import voice
        voice.speak(text)
    except Exception:
        pass


def _notify(title, text):
    try:
        import voice
        voice.notify("{}: {}".format(title, text))
    except Exception:
        pass


def run_task_text(command):
    """تنفيذ أمر نصي عبر إيكو (المسار الكامل بالطبقات) — أفضل جهد."""
    try:
        import eiko
        result = eiko.run_task(command)
        return bool((result or {}).get("success"))
    except Exception as e:
        print("الاستباقية: تعذر تنفيذ «{}»: {}".format(command, e))
        return False


def ask_yes_no(question):
    """سؤال صوتي نعم/لا (نفس أسلوب _voice_confirm في eiko)."""
    try:
        import voice
        voice.speak(question + " قل نعم أو لا.")
        answer = voice.listen_once() or ""
        return any(w in answer for w in ("نعم", "ايوه", "ايه", "اوكي", "أوكي", "اوك"))
    except Exception:
        return False


def process_due(due_items):
    """معالجة الأنماط المستحقة: اقتراح أو تنفيذ تلقائي."""
    for item in due_items:
        pid = item["pattern_id"]
        action = item.get("action") or {}
        proactive.mark_triggered(pid)
        if action.get("auto_execute"):
            command = action.get("command") or action.get("suggest") or ""
            print("استباقية (تلقائي): " + command)
            _voice_say("سأنفّذ الآن: " + command)
            ok = run_task_text(command)
            proactive.record_decision(pid, ok)
        else:
            suggestion = item.get("text", "اقتراح جاهز")
            print("استباقية: " + suggestion)
            _voice_say(suggestion)
            _notify("إيكو يستبق", suggestion)
            # اقتراح صوتي بإجابة نعم/لا إن كنا في وضع الاستماع
            # (بلا استماع متاح نكتفي بالإشعار — القرار يُسجل عند التفاعل اللاحق)


def check_notifications_event_patterns():
    """محفزات الإشعارات (11.2 الحدثي) — يقرأ آخر إشعارات التطبيق ويطابق."""
    try:
        import phone
        res = phone.notifications(limit=8)
        if not res.get("ok"):
            return []
        items = res.get("notifications", []) or []
        senders = set()
        for n in items:
            title = str(n.get("title") or n.get("text") or "").strip()
            if title:
                senders.add(title.split(":", 1)[0].split(" ", 1)[0])
        for sender in senders:
            due = proactive.on_notification(sender)
            if due:
                process_due(due)
        return list(senders)
    except Exception:
        return []


def run_loop(interval_seconds=60, detect_every_minutes=30):
    """حلقة العامل: فحص الأنماط كل دقيقة + اكتشاف أنماط جديدة كل 30 دقيقة."""
    print("عامل الاستباقية يعمل (فحص كل {} ثانية).".format(interval_seconds))
    last_detect = 0.0
    while True:
        try:
            due = proactive.check_triggers()
            if due:
                process_due(due)
            for s in proactive.due_scheduled_actions():
                command = (s.get("program") or {}).get("command", "")
                if command:
                    print("مجدول: " + command)
                    _voice_say("الوقت: " + command)
                    run_task_text(command)
                    proactive.mark_run(s["action_id"])
            check_notifications_event_patterns()
            if time.time() - last_detect > detect_every_minutes * 60:
                last_detect = time.time()
                added = proactive.detect_time_patterns()
                for p in added:
                    print("نمط جديد مكتشف: {} (معطّل — فعّله بـ --patterns enable <id>)".format(
                        p["trigger"]))
        except Exception as e:
            print("خطأ في دورة الاستباقية: {}".format(e))
        time.sleep(interval_seconds)


def main():
    run_loop()


if __name__ == "__main__":
    main()
