# -*- coding: utf-8 -*-
"""
متعلم الإخفاق (الخطوة 3 — failure_learner.py):
بعد 3 إخفاقات لنفس اسم المهمة → ياقترح دخول وضع العرض لتعليمها.
يستدعيه eiko.py عند فشل كل الطبقات، وintensive_trainer عند فشل إعادة التشغيل.
"""
from training import trajectory_db


def failure_count(task_name):
    """كم مرة فشلت هذه المهمة حتى الآن؟"""
    # نقرأ العدد من آخر سجلات الإخفاق دون زيادة
    import sqlite3
    with trajectory_db._conn() as c:
        row = c.execute(
            "SELECT COUNT(*) FROM failures WHERE task_name = ?", (task_name,)
        ).fetchone()
    return row[0]


def record_failure(task_name):
    """
    تسجيل إخفاق جديد. يرجع True إذا بلغت 3 — آن وقت التعليم.
    """
    count = trajectory_db.record_failure(task_name)
    return count >= 3


def reset(task_name):
    """تصفير عداد الإخفاق — بعد تعليم المهمة بنجاح"""
    trajectory_db.reset_failures(task_name)
