# -*- coding: utf-8 -*-
"""
v2 القسم 13.2 — الحاجز السلوكي (Behavior Guard):
- تكرار نفس الأداة أكثر من 5 مرات في 60 ثانية → «حلقة تكرار» → أوقف وأعد تقريراً.
- استدعاء أدوات البحث أكثر من 10 مرات في مهمة واحدة → «بحث زائد» → أوقف.
- محاولة استدعاء أداة محظورة (banned_tools) → رفض + تسجيل.
- تكرار نفس الحدث السلبي 3 مرات في أسبوع → قاعدة تصحيحية تلقائية
  (جدول behavior_rules) تحظر الأداة السلوكية حتى المراجعة.

فحص ذاتي: python behavior_guard.py --test
"""
import argparse
import json
import time
from collections import defaultdict, deque

import learning

DB_CONN = learning._conn

# نوافذ الحماية (قابلة للتغيير من config: behavior_guard)
LOOP_WINDOW_S = 60.0
LOOP_MAX_CALLS = 5
SEARCH_MAX_PER_TASK = 10

SEARCH_TOOLS = ("search_files", "read_file", "get_location", "get_notifications")
DEFAULT_BANNED = ["delete_file", "format_device", "send_money"]

# ذاكرة الحاجز (خفيفة — بلا استمرارية بين الجلسات إلا القواعد)
_calls = defaultdict(deque)
_task_calls = defaultdict(int)
_blocks = []


def _cfg():
    try:
        import security
        return security.CONFIG.get("behavior_guard") or {}
    except Exception:
        return {}


def enabled():
    return bool(_cfg().get("enabled", True))


def _window():
    return float(_cfg().get("loop_window_s", LOOP_WINDOW_S))


def _loop_max():
    return int(_cfg().get("loop_max_calls", LOOP_MAX_CALLS))


def banned_tools():
    banned = list(DEFAULT_BANNED)
    extra = _cfg().get("banned_tools") or []
    banned.extend([str(b) for b in extra])
    return banned


def pre(tool, task_id=None):
    """
    قبل كل استدعاء أداة: يرجع سبب الإيقاف (نص) أو None إذا سمح.
    يسجل الحدث السلبي ويطبّق قاعدة تلقائية بعد تكراره 3 مرات في أسبوع.
    """
    if not enabled():
        return None
    now = time.time()
    tool = str(tool)
    if tool in banned_tools():
        reason = "أداة محظورة: {} — الطلب مرفوض ومسجل".format(tool)
        _record_block(tool, reason)
        return reason
    win = _calls[tool]
    win.append(now)
    while win and now - win[0] > _window():
        win.popleft()
    if len(win) > _loop_max():
        reason = "حلقة تكرار: {} {} مرات في {} ثانية — توقفت".format(
            tool, len(win), int(_window()))
        _record_block(tool, reason)
        return reason
    if tool in SEARCH_TOOLS:
        key = str(task_id or "_")
        _task_calls[(tool, key)] += 1
        if _task_calls[(tool, key)] > SEARCH_MAX_PER_TASK:
            reason = "بحث زائد: {} أكثر من {} مرة في نفس المهمة".format(
                tool, SEARCH_MAX_PER_TASK)
            _record_block(tool, reason)
            return reason
    return None


def post(tool, ok):
    """بعد كل استدعاء: نجاح يفرّغ عدادات الحلقة لهذه الأداة."""
    if ok:
        _calls[str(tool)].clear()
    return None


def new_task(task_id=None):
    """بدء مهمة جديدة: تصفير عدادات المهمة."""
    _task_calls.clear()
    return None


def blocks():
    """الأحداث السلبية المسجلة في هذه الجلسة (للعرض والتقرير)."""
    return list(_blocks)


def _record_block(tool, reason):
    """تسجيل الحدث السلبي + قاعدة تلقائية عند تكراره 3 مرات في أسبوع."""
    _blocks.append({"tool": str(tool), "reason": reason, "t": round(time.time(), 3)})
    try:
        import audit
        audit.log("behavior_guard", {"tool": str(tool)}, False, reason)
    except Exception:
        pass
    try:
        with DB_CONN() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS behavior_rules "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, rule TEXT, tool TEXT, ts REAL)")
            week_ago = time.time() - 7 * 86400
            n = c.execute(
                "SELECT COUNT(*) FROM behavior_rules WHERE tool = ? AND ts > ?",
                (str(tool), week_ago)).fetchone()[0]
            if n + 1 >= 3:
                # نمط سلبي متكرر خلال أسبوع → قاعدة تصحيحية تلقائية
                c.execute(
                    "INSERT INTO behavior_rules (rule, tool, ts) VALUES (?,?,?)",
                    (json.dumps({"action": "auto_limit", "tool": str(tool),
                                 "max_per_window": _loop_max()}, ensure_ascii=False),
                     str(tool), time.time()))
    except Exception:
        pass


def rules():
    """القواعد التصحيحية المسجلة (تُعرض في --stats للتقرير)."""
    try:
        with DB_CONN() as c:
            c.execute(
                "CREATE TABLE IF NOT EXISTS behavior_rules "
                "(id INTEGER PRIMARY KEY AUTOINCREMENT, rule TEXT, tool TEXT, ts REAL)")
            rows = c.execute(
                "SELECT id, rule, tool, ts FROM behavior_rules ORDER BY id DESC LIMIT 50"
            ).fetchall()
        return [dict(zip(("id", "rule", "tool", "ts"), r)) for r in rows]
    except Exception:
        return []


def self_test():
    """فحص ذاتي: حلقة تكرار وهمية (6 نداءات سريعة) يجب أن تُكتشف وتُوقف."""
    new_task("selftest")
    saw_block = None
    for i in range(_loop_max() + 2):
        reason = pre("toggle_torch", task_id="selftest")
        if reason:
            saw_block = reason
            break
    banned_reason = pre("delete_file", task_id="selftest")
    ok = bool(saw_block) and bool(banned_reason)
    print("فحص الحاجز السلوكي:")
    print("  حلقة التكرار: " + (saw_block or "لم تُكتشف — خلل!"))
    print("  الأداة المحظورة: " + (banned_reason or "لم تُرفض — خلل!"))
    print("النتيجة: " + ("ناجح" if ok else "فاشل"))
    return ok


def main():
    parser = argparse.ArgumentParser(description="الحاجز السلوكي لإيكو (v2 — 13.2)")
    parser.add_argument("--test", action="store_true", help="فحص ذاتي بحلقة وهمية")
    args = parser.parse_args()
    if args.test:
        raise SystemExit(0 if self_test() else 1)
    print("الحاجز السلوكي يعمل داخل تنفيذ الأدوات (tools/base.py: run_tool).")
    print("الفحص الذاتي: python behavior_guard.py --test")


if __name__ == "__main__":
    main()
