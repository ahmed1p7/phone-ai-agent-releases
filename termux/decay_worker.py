# -*- coding: utf-8 -*-
"""
v2 القسم 9.3 — عامل النسيان (decay_worker):
يخفض طاقة السجلات غير المستخدمة 10% كل 6 ساعات ويحذف من نزل تحت 0.2
(عدا المحصّنة بذاتها — مرتبطة بمهارة متبلورة).

تشغيل:
  python decay_worker.py --once     # دورة واحدة الآن (يستعملها الجدولة/الاختبار)
  python decay_worker.py --loop     # حلقة دائمة كل 6 ساعات (يستدعيها daemon كخيط)
"""
import argparse
import time

import memory_layers


def run_once():
    stats = memory_layers.decay()
    print("النسيان: خُفّضت طاقة {} عرضية و{} دلالية، وحُذف {} سجلاً ({} محصّنة)".format(
        stats["decayed_episodic"], stats["decayed_semantic"],
        stats["deleted"], stats["immune"]))
    return stats


def run_loop(period_hours=6.0):
    print("عامل النسيان يعمل كل {} ساعات.".format(period_hours))
    while True:
        try:
            run_once()
        except Exception as e:
            print("خطأ في دورة النسيان: {}".format(e))
        time.sleep(period_hours * 3600)


def main():
    parser = argparse.ArgumentParser(description="عامل النسيان في ذاكرة إيكو (v2)")
    parser.add_argument("--once", action="store_true", help="دورة واحدة الآن")
    parser.add_argument("--loop", action="store_true", help="حلقة كل 6 ساعات")
    args = parser.parse_args()
    if args.loop:
        run_loop()
    else:
        run_once()


if __name__ == "__main__":
    main()
