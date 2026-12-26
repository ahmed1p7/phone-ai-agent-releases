# -*- coding: utf-8 -*-
"""
نقطة أوامر التدريب في إيكو (الخطوة 3):
    python train.py demo <اسم_المهمة>       وضع العرض: تعليم خطوة خطوة
    python train.py intensive               إعادة كل مهمة 10 مرات وقياس النجاح
    python train.py intensive --n 20 --task "اسم"
    python train.py stats                   إحصائيات التدريب
    python train.py failures                أسماء المهام الفاشلة
"""
import argparse
import json
import sys

import phone


def main():
    parser = argparse.ArgumentParser(
        description="تدريب إيكو: وضع العرض + التدريب المكثف"
    )
    sub = parser.add_subparsers(dest="cmd")

    p_demo = sub.add_parser("demo", help="تعليم مهمة جديدة خطوة خطوة")
    p_demo.add_argument("task_name", help="اسم المهمة (بالعربية) مثل: فتح واتساب")
    p_demo.add_argument("--verbose", "-v", action="store_true")

    p_int = sub.add_parser("intensive", help="إعادة كل مهمة N مرة وقياس النجاح")
    p_int.add_argument("--n", type=int, default=10, help="عدد المرات (افتراضي 10)")
    p_int.add_argument("--task", default=None, help="التصفية باسم مهمة")
    p_int.add_argument("--verbose", "-v", action="store_true")

    sub.add_parser("stats", help="إحصائيات التدريب")
    sub.add_parser("failures", help="أسماء المهام التي فشلت")

    args = parser.parse_args()

    if not args.cmd:
        parser.print_help()
        return

    # demo وintensive يحتاجان الهاتف — أما stats/failures فلا
    if args.cmd in ("demo", "intensive"):
        if not phone.wait_app(8):
            print("تطبيق «إيكو» غير متصل — فعّل الخدمة أولاً.")
            sys.exit(1)

    if args.cmd == "demo":
        from training import recorder
        recorder.demo(args.task_name, verbose=args.verbose)

    elif args.cmd == "intensive":
        from training import intensive_trainer
        intensive_trainer.run_intensive(
            n=args.n, task_filter=args.task, verbose=args.verbose,
        )

    elif args.cmd == "stats":
        from training import trajectory_db
        print(json.dumps(trajectory_db.stats(), ensure_ascii=False, indent=2))

    elif args.cmd == "failures":
        from training import trajectory_db
        from matcher.normalize import normalize
        import sqlite3
        with trajectory_db._conn() as c:
            rows = c.execute(
                "SELECT task_name, COUNT(*) FROM failures GROUP BY task_name ORDER BY 2 DESC"
            ).fetchall()
        if not rows:
            print("لا إخفاقات مسجلة.")
        else:
            for name, count in rows:
                mark = " ← علّمها: python train.py demo \"{}\"".format(name) if count >= 3 else ""
                print("«{}»: {} إخفاق/إخفاقات{}".format(name, count, mark))


if __name__ == "__main__":
    main()
