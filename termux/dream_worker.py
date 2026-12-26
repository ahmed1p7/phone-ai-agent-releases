# -*- coding: utf-8 -*-
"""
v2 القسم 9.4 — «الحلم» في الخلفية (dream_worker):
يعمل فقط عندما: الهاتف على الشاحن + WiFi + الشاشة مغلقة (اختياري) + البطارية > 50%.
مهامه (كلها محلية 100% — لا شيء يخرج من الهاتف):
  1) دمج السجلات المتشابهة في semantic_memory.
  2) رفع ثقة الحقائق المتكررة (تثبيت عند >= 0.7 بعد >= 3 مشاهدات).
  3) اقتراح مهارات جديدة من أنماط متكررة في episodic_memory.
  4) حذف السجلات منخفضة الطاقة (عدا المحصّنة).

تشغيل:
  python dream_worker.py --once   # دورة واحدة بلا شروط (للاختبار والتحقق 15.6)
  python dream_worker.py          # دورة كاملة تحقق الشروط أولاً
  python dream_worker.py --loop   # حلقة دائمة (يستدعيها daemon كخيط اختياري)
 قابل للتعطيل من config.json: features.dream = false
"""
import argparse
import time

import memory_layers


def _enabled():
    try:
        import security
        return bool((security.CONFIG.get("features") or {}).get("dream", True))
    except Exception:
        return True


def run_once(force=False):
    """حلم واحد: تحقق الشروط (إلا مع force) ثم تنفيذ المهام وإرجاع التقرير."""
    if not _enabled():
        print("الحلم معطّل (features.dream = false في config.json).")
        return []
    if not force:
        ok, why = memory_layers.dream_conditions()
        if not ok:
            print("الحلم الآن غير مسموح: " + why)
            return []
        print("شروط الحلم متحققة: " + why)
    report = memory_layers.dream()
    for line in report:
        print("- " + line)
    return report


def run_loop(period_minutes=30):
    """حلقة اختيارية: يفحص الشروط كل 30 دقيقة وينام إن تحققت."""
    print("عامل الحلم يعمل (يفحص الشروط كل {} دقيقة).".format(period_minutes))
    while True:
        try:
            run_once()
        except Exception as e:
            print("خطأ في دورة الحلم: {}".format(e))
        time.sleep(period_minutes * 60)


def main():
    parser = argparse.ArgumentParser(description="«حلم» إيكو في الخلفية (v2 — القسم 9.4)")
    parser.add_argument("--once", action="store_true",
                        help="تنفيذ دورة واحدة الآن بلا فحص شروط (اختبار)")
    parser.add_argument("--loop", action="store_true", help="حلقة دائمة بفحص الشروط")
    args = parser.parse_args()
    if args.loop:
        run_loop()
    else:
        run_once(force=args.once)


if __name__ == "__main__":
    main()
