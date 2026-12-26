# -*- coding: utf-8 -*-
"""
v2 — مشغّل عمال الخلفية داخل الوكيل الدائم (daemon.py يستدعي start_all):
- proactive_worker (القسم 11.3): فحص الأنماط كل دقيقة (features.proactivity).
- scheduler_worker (11.4): الأفعال المجدولة كل 30 ثانية (features.scheduler).
- decay_worker (9.3): النسيان كل 6 ساعات (features.decay).
- dream_worker (9.4): الحلم عند تحقق الشروط كل 30 دقيقة (features.dream).
كل عامل خيط daemon — يموت مع الوكيل، وكل واحد قابل للتعطيل من config.json
(features.*) — قيد 6.
"""
import threading


def _feature(key, default=True):
    try:
        import security
        return bool((security.CONFIG.get("features") or {}).get(key, default))
    except Exception:
        return default


def _start(name, target):
    t = threading.Thread(target=target, name="eiko-" + name, daemon=True)
    t.start()
    return t


def start_all(log=None):
    """تشغيل كل العمال المفعّلين — يرجع أسماء ما بدأ فعلاً."""
    started = []
    try:
        if _feature("proactivity"):
            import proactive_worker
            _start("proactive", lambda: proactive_worker.run_loop(
                interval_seconds=60))
            started.append("proactivity")
        if _feature("scheduler"):
            import scheduler_worker
            _start("scheduler", lambda: scheduler_worker.run_loop(
                interval_seconds=30))
            started.append("scheduler")
        if _feature("decay"):
            import decay_worker
            _start("decay", lambda: decay_worker.run_loop(period_hours=6.0))
            started.append("decay")
        if _feature("dream"):
            import dream_worker
            _start("dream", lambda: dream_worker.run_loop(period_minutes=30))
            started.append("dream")
    except Exception as e:
        if log:
            log("عمال الخلفية: تعذر بدء أحدهم: {}".format(e))
    if started and log:
        log("عمال الخلفية النشطون: " + "، ".join(started))
    return started
