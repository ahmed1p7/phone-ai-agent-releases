# -*- coding: utf-8 -*-
"""
قاعدة مسارات التدريب (الخطوة 3) — SQLite في /sdcard/Eiko/trajectories.db:
- trajectories: كل مهمة عُلِّمت (demo) أو رُصدت، مع إحصاءات تشغيلها.
- steps: خطوات كل مسار بالترتيب (الإجراء الفعلي الذي نُفِّذ فعلاً).
- failures: عدّ إخفاقات كل اسم مهمة (يستخدمه failure_learner).
"""
import json
import os
import sqlite3
import time

import paths

DB_PATH = paths.TRAJECTORIES_DB


def _conn():
    paths.ensure_dirs()
    return sqlite3.connect(DB_PATH)


def init():
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS trajectories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_name TEXT NOT NULL,
                source TEXT DEFAULT 'demo',
                actions TEXT NOT NULL,
                success INTEGER DEFAULT 1,
                created REAL DEFAULT 0,
                run_count INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0,
                needs_review INTEGER DEFAULT 0
            )"""
        )
        # ترقية قواعد قديمة (M4): عمود مراجعة المسارات عند تحديث التطبيق
        try:
            c.execute("ALTER TABLE trajectories ADD COLUMN needs_review INTEGER DEFAULT 0")
        except sqlite3.OperationalError:
            pass  # العمود موجود أصلاً
        c.execute(
            """CREATE TABLE IF NOT EXISTS steps (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                trajectory_id INTEGER NOT NULL,
                seq INTEGER NOT NULL,
                action TEXT NOT NULL,
                args TEXT DEFAULT '{}',
                note TEXT DEFAULT ''
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS failures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_name TEXT NOT NULL,
                created REAL DEFAULT 0
            )"""
        )


def save_trajectory(task_name, steps, source="demo", success=True):
    """
    حفظ مسار جديد مع خطواته.
    steps: [{"action","args",...}] كما نُفِّذت فعلاً.
    يرجع معرف المسار.
    """
    init()
    now = time.time()
    with _conn() as c:
        cur = c.execute(
            """INSERT INTO trajectories(task_name, source, actions, success, created,
               run_count, success_count) VALUES (?,?,?,?,?,1,?)""",
            (task_name, source, json.dumps(steps, ensure_ascii=False),
             1 if success else 0, now, 1 if success else 0),
        )
        traj_id = cur.lastrowid
        for i, step in enumerate(steps):
            c.execute(
                "INSERT INTO steps(trajectory_id, seq, action, args, note) VALUES (?,?,?,?,?)",
                (traj_id, i, step.get("action", ""),
                 json.dumps(step.get("args", {}), ensure_ascii=False),
                 step.get("note", "")),
            )
    return traj_id


def list_trajectories():
    """كل المسارات مع إحصاءاتها"""
    init()
    with _conn() as c:
        rows = c.execute(
            "SELECT id, task_name, source, success, created, run_count, success_count, needs_review "
            "FROM trajectories ORDER BY id DESC"
        ).fetchall()
    return [
        {
            "id": r[0], "task_name": r[1], "source": r[2], "success": bool(r[3]),
            "created": r[4], "run_count": r[5], "success_count": r[6],
            "needs_review": bool(r[7] or 0),
        } for r in rows
    ]


def get_actions(traj_id):
    """خطوات مسار معين كما حُفظت"""
    init()
    with _conn() as c:
        row = c.execute(
            "SELECT actions FROM trajectories WHERE id = ?", (traj_id,)
        ).fetchone()
    return json.loads(row[0]) if row else []


def find_by_name(task_name):
    """أول مسار ناجح بهذا الاسم"""
    init()
    with _conn() as c:
        row = c.execute(
            "SELECT id, actions FROM trajectories WHERE task_name = ? AND success = 1 "
            "ORDER BY id DESC LIMIT 1", (task_name,)
        ).fetchone()
    if not row:
        return None
    return {"id": row[0], "actions": json.loads(row[1])}


def record_run(traj_id, ok):
    """تسجيل محاولة إعادة تشغيل مسار (يستخدمها intensive_trainer)"""
    with _conn() as c:
        c.execute(
            "UPDATE trajectories SET run_count = run_count + 1, success_count = success_count + ? "
            "WHERE id = ?", (1 if ok else 0, traj_id),
        )


def record_failure(task_name):
    """تسجيل إخفاق لاسم مهمة — يرجع عدد الإخفاقات المسجلة"""
    init()
    with _conn() as c:
        c.execute(
            "INSERT INTO failures(task_name, created) VALUES (?,?)",
            (task_name, time.time()),
        )
        row = c.execute(
            "SELECT COUNT(*) FROM failures WHERE task_name = ?", (task_name,)
        ).fetchone()
    return row[0]


def reset_failures(task_name):
    """تصفير عداد الإخفاق بعد تعليم المهمة بنجاح"""
    init()
    with _conn() as c:
        c.execute("DELETE FROM failures WHERE task_name = ?", (task_name,))


def stats():
    """إحصائيات التدريب"""
    init()
    with _conn() as c:
        trajs = c.execute("SELECT COUNT(*) FROM trajectories").fetchone()[0]
        demos = c.execute("SELECT COUNT(*) FROM trajectories WHERE source='demo'").fetchone()[0]
        runs = c.execute(
            "SELECT COUNT(*) FROM trajectories WHERE run_count >= 10 AND "
            "success_count * 1.0 / run_count > 0.95"
        ).fetchone()[0]
        fails = c.execute("SELECT COUNT(*) FROM failures").fetchone()[0]
        try:
            needs_review = c.execute(
                "SELECT COUNT(*) FROM trajectories WHERE needs_review = 1").fetchone()[0]
        except sqlite3.OperationalError:
            needs_review = 0
    return {"trajectories": trajs, "demos": demos, "intensive_passed": runs,
            "failure_records": fails, "needs_review": needs_review}


def mark_needs_review(package):
    """
    M4 — تعليم مسارات تطبيق معين «تحتاج مراجعة» (عند تحديث التطبيق) — لا حذف:
    أي مسار في خطواته open_app على هذه الحزمة (أو اسمها في الخطوات) يُعلَّم.
    يرجع عدد المسارات المعلَّمة.
    """
    init()
    marked = 0
    with _conn() as c:
        rows = c.execute("SELECT id, actions FROM trajectories").fetchall()
        for traj_id, actions in rows:
            if package and package in (actions or ""):
                c.execute("UPDATE trajectories SET needs_review = 1 WHERE id = ?", (traj_id,))
                marked += 1
    return marked
