# -*- coding: utf-8 -*-
"""
التعلم التلقائي بالتكرار (الخطوة 6):
- تكرار نفس تسلسل الإجراءات 3 مرات خلال 24 ساعة → اقتراح حفظه كمهمة.
- نجاح > 95% بعد 10 مرات → نقل المهمة إلى المهام الموثوقة (trusted).
تعمل على قاعدة tasks.db نفسها (جدول patterns) — لا حذف ولا تعارض.
"""
import hashlib
import json
import sqlite3
import time

import learning
import paths

DB_PATH = paths.TASKS_DB

# تُحتسى خطوة النقر بالإحداثيات ضمن شبكة 48 بكسل — حتى يتطابق التسلسل
# ولو انزاحت النقرات قليلاً بين المرات (شاشة تتحرك قليلاً).
_GRID = 48


def _signature(actions):
    """
    بصمة مستقرة لتسلسل إجراءات: (اسم الإجراء + وسائطه المؤقّتة للأقرب شبكة).
    تتجاهل الترتيب داخل args والنصوص الطويلة — يهم التسلسل والهدف.
    """
    parts = []
    for step in actions or []:
        action = step.get("action", "")
        args = step.get("args") or {}
        a = {k: v for k, v in args.items()}
        for key in ("x", "y", "x1", "y1", "x2", "y2"):
            if key in a:
                try:
                    # floor على شبكة 48px: انزياح النقر < 48px يبقى في نفس الخلية
                    a[key] = int(float(a[key]) / _GRID)
                except Exception:
                    pass
        parts.append("{}|{}".format(action, sorted(a.items(), key=str)))
    blob = ";".join(parts)
    return hashlib.md5(blob.encode("utf-8")).hexdigest()


def init():
    with learning._conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS patterns (
                sig TEXT PRIMARY KEY,
                actions TEXT NOT NULL,
                count INTEGER DEFAULT 0,
                first_seen REAL DEFAULT 0,
                last_seen REAL DEFAULT 0,
                suggested INTEGER DEFAULT 0
            )"""
        )


def observe(actions):
    """
    تسجيل مشاهدة لتسلسل إجراءات.
    يرجع True إذا آن أوان اقتراح حفظه على المستخدم (تكرار 3 خلال 24 ساعة).
    """
    if not actions:
        return False
    init()
    sig = _signature(actions)
    now = time.time()
    with learning._conn() as c:
        row = c.execute(
            "SELECT count, first_seen, suggested FROM patterns WHERE sig = ?", (sig,)
        ).fetchone()
        if row:
            count, first_seen, suggested = row
            # نافذة 24 ساعة: إن انقضت نبدأ عدّاً جديداً
            if now - first_seen > 86400:
                count, first_seen = 0, now
            count += 1
            do_suggest = (count >= 3) and not suggested
            if count >= 3:
                suggested = 1
            c.execute(
                "UPDATE patterns SET count=?, first_seen=?, last_seen=?, suggested=? WHERE sig=?",
                (count, first_seen, now, suggested, sig),
            )
            return do_suggest
        c.execute(
            "INSERT INTO patterns(sig, actions, count, first_seen, last_seen, suggested) VALUES (?,?,?,?,?,0)",
            (sig, json.dumps(actions, ensure_ascii=False), 1, now, now),
        )
    return False


def promote_trusted():
    """
    فحص كل المهام: نقل التي حققت نجاحاً > 95% بعد 10 مرات إلى الموثوقة.
    يرجع قائمة الأوامر التي رُقّيت الآن (لعرضها للمستخدم).
    """
    promoted = []
    try:
        with learning._conn() as c:
            rows = c.execute("SELECT id, command FROM tasks WHERE trusted = 0").fetchall()
        for task_id, command in rows:
            if learning.mark_trusted_if_eligible(task_id):
                promoted.append(command)
    except Exception:
        pass
    return promoted


def suggest_text(actions):
    """نص الاقتراح الذي يُعرض على المستخدم عند تكرار تسلسل"""
    n = len(actions or [])
    return ("لاحظ إيكو تكرار نفس التسلسل ({} خطوة) 3 مرات خلال 24 ساعة.\n"
            "لحفظه كمهمة موثوقة سمّه وشغّل:\n"
            "  python train.py demo \"اسم_المهمة\"".format(n))


def detect_proactive_patterns(min_repeat=3):
    """
    v2 القسم 11.2 — توسيع المكتشف: أنماط الاستباقية الزمنية/الحدثية من
    episodic_memory («يتصل بأحمد كل يوم ~5 مساءً») تُخزَّن في proactive_patterns
    (معطّلة افتراضياً حتى يوافق المستخدم). يرجع الأنماط المضافة.
    """
    try:
        import proactive
        return proactive.detect_time_patterns(min_repeat=min_repeat)
    except Exception:
        return []


def promote_trusted():
    """
    فحص كل المهام: نقل التي حققت نجاحاً > 95% بعد 10 مرات إلى الموثوقة.
    يرجع قائمة الأوامر التي رُقّيت الآن (لعرضها للمستخدم).
    """
    promoted = []
    try:
        with learning._conn() as c:
            rows = c.execute("SELECT id, command FROM tasks WHERE trusted = 0").fetchall()
        for task_id, command in rows:
            if learning.mark_trusted_if_eligible(task_id):
                promoted.append(command)
    except Exception:
        pass
    return promoted
