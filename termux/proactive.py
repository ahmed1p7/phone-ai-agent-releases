# -*- coding: utf-8 -*-
"""
v2 القسم 11 — الاستباقية:
- جدول proactive_patterns: (type: time_based/event_based/sequence_based,
  trigger JSON، suggested_action JSON، enabled، last_triggered_at، عدادات
  القبول/الرفض).
- الاكتشاف: توسيع pattern_detector (11.2) يجد «المستخدم يتصل بأحمد كل يوم ~5
  مساءً» من episodic_memory وينشئ نمطاً زمنياً.
- التنفيذ: proactive_worker يفحص الأنماط كل دقيقة → عند تحقق الشرط:
  اقتراح صوتي/إشعار (أو تنفيذ مباشر عند auto_execute بعد 3 قبولات).
  رفض 3 مرات متتالية → تعطيل تلقائي. قبول 3 مرات → اقتراح ترقية إلى
  تنفيذ تلقائي (لا تُفعَّل إلا بموافقة صريحة من --patterns auto <id>).
- جدول scheduled_actions (11.4): أفعال مجدولة بصيغة "HH:MM" يومياً
  (أو "كل N دقيقة") تنفذها scheduler_worker عبر threading.Timer بسيط
  (لا مكتبات ثقيلة — قيد 5).
"""
import json
import time

import learning

DB_CONN = learning._conn

_RECHECK_COOLDOWN_HOURS = 20.0
_AUTO_AFTER_ACCEPTS = 3
_DISABLE_AFTER_REJECTS = 3


def _enabled():
    try:
        import security
        return bool((security.CONFIG.get("features") or {}).get("proactivity", True))
    except Exception:
        return True


def init():
    with DB_CONN() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS proactive_patterns (
                pattern_id INTEGER PRIMARY KEY AUTOINCREMENT,
                type TEXT DEFAULT 'time_based',
                trigger TEXT DEFAULT '{}',
                suggested_action TEXT DEFAULT '{}',
                enabled INTEGER DEFAULT 1,
                last_triggered_at REAL DEFAULT 0,
                user_accepted_count INTEGER DEFAULT 0,
                user_rejected_count INTEGER DEFAULT 0
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS scheduled_actions (
                action_id INTEGER PRIMARY KEY AUTOINCREMENT,
                cron_expr TEXT DEFAULT '',
                action_program TEXT DEFAULT '{}',
                enabled INTEGER DEFAULT 1,
                last_run REAL DEFAULT 0
            )"""
        )


# ================= إنشاء الأنماط واكتشافها (11.1/11.2) =================

def add_pattern(ptype, trigger, action, enabled=True):
    """إضافة نمط يدوياً أو من الاكتشاف — trigger وaction قواميس JSON."""
    init()
    with DB_CONN() as c:
        c.execute(
            "INSERT INTO proactive_patterns (type, trigger, suggested_action, enabled) "
            "VALUES (?,?,?,?)",
            (str(ptype), json.dumps(trigger or {}, ensure_ascii=False),
             json.dumps(action or {}, ensure_ascii=False), 1 if enabled else 0))
    return True


def detect_time_patterns(min_repeat=3):
    """
    11.2 — اكتشاف أنماط زمنية من episodic_memory: تجميع (النية+الجهة+الساعة)
    — تكرار >= 3 خلال أيام مختلفة → نمط مقترح (لا يُفعَّل تلقائياً).
    يرجع الأنماط الجديدة المضافة.
    """
    if not _enabled():
        return []
    init()
    try:
        with DB_CONN() as c:
            rows = c.execute(
                "SELECT task, ts FROM episodic_memory WHERE outcome = 1 "
                "ORDER BY ts DESC LIMIT 400").fetchall()
    except Exception:
        return []
    if not rows:
        return []
    buckets = {}
    days_seen = {}
    for task, ts in rows:
        try:
            name, params = learning.abstract_skill(task)
        except Exception:
            continue
        if not name:
            continue
        who = (params or {}).get("recipient") or (params or {}).get("target") or \
            (params or {}).get("app") or ""
        lt = time.localtime(float(ts or 0))
        key = (name, str(who), lt.tm_hour)
        buckets.setdefault(key, []).append(task)
        days_seen.setdefault(key, set()).add(lt.tm_yday)
    existing = set()
    try:
        with DB_CONN() as c:
            for (trig, act) in c.execute(
                    "SELECT trigger, suggested_action FROM proactive_patterns").fetchall():
                try:
                    t = json.loads(trig or "{}")
                    existing.add((str(t.get("skill")), str(t.get("who"))))
                except Exception:
                    pass
    except Exception:
        pass
    added = []
    for (name, who, hour), tasks in buckets.items():
        if len(tasks) < int(min_repeat):
            continue
        if (name, who) in existing:
            continue
        trigger = {"time": "{:02d}:00".format(hour), "days": [0, 1, 2, 3, 4, 5, 6],
                   "skill": name, "who": who}
        action = {"suggest": name, "who": who, "examples": tasks[:2]}
        add_pattern("time_based", trigger, action, enabled=False)
        added.append({"type": "time_based", "trigger": trigger, "action": action})
    return added


def patterns_list():
    init()
    with DB_CONN() as c:
        rows = c.execute(
            "SELECT pattern_id, type, trigger, suggested_action, enabled, "
            "last_triggered_at, user_accepted_count, user_rejected_count "
            "FROM proactive_patterns ORDER BY pattern_id").fetchall()
    out = []
    for r in rows:
        d = dict(zip(("pattern_id", "type", "trigger", "suggested_action", "enabled",
                      "last_triggered_at", "user_accepted_count", "user_rejected_count"), r))
        for k in ("trigger", "suggested_action"):
            try:
                d[k] = json.loads(d[k] or "{}")
            except Exception:
                d[k] = {}
        out.append(d)
    return out


# ================= فحص المحفزات (11.3) =================

def check_triggers(now_struct=None, tolerance_minutes=2):
    """
    الأنماط المستحقة الآن (time_based: ضمن نافذة دقيقتين ولم تُطلق خلال 20 ساعة؛
    event_based: عبر on_notification المنفصلة).
    يرجع قائمة {pattern_id, text, action} — التنفيذ/الاقتراح على عامل الاستباقية.
    """
    init()
    now = now_struct or time.localtime()
    now_hm = now.tm_hour * 60 + now.tm_min
    today_day = now.tm_yday
    due = []
    for p in patterns_list():
        if not p["enabled"]:
            continue
        trig = p["trigger"] or {}
        if p["type"] == "time_based":
            try:
                hh, mm = str(trig.get("time", "00:00")).split(":")
                t_min = int(hh) * 60 + int(mm)
            except Exception:
                continue
            if abs(now_hm - t_min) > tolerance_minutes:
                continue
            # مرة واحدة في اليوم: لم تُطلق اليوم (خلال 20 ساعة)
            if p["last_triggered_at"] and time.time() - p["last_triggered_at"] < \
                    _RECHECK_COOLDOWN_HOURS * 3600:
                continue
            action = p["suggested_action"] or {}
            who = trig.get("who") or action.get("who") or ""
            skill = trig.get("skill") or action.get("suggest") or "أمر"
            text = "عادة توقيتك: هل تريد {}{} الآن؟".format(
                skill, (" مع " + who) if who else "")
            due.append({"pattern_id": p["pattern_id"], "text": text, "action": action})
    return due


def on_notification(sender, text=""):
    """
    محفز حدثي (11.2): «عند وصول إشعار من خالد → اقترح فتح واتساب».
    يستدعيه العامل عند ظهور إشعار جديد مطابق لنمط event_based.
    """
    init()
    out = []
    for p in patterns_list():
        if not p["enabled"] or p["type"] != "event_based":
            continue
        trig = p["trigger"] or {}
        if str(trig.get("notification_from", "")) == str(sender):
            action = p["suggested_action"] or {}
            if p["last_triggered_at"] and time.time() - p["last_triggered_at"] < 3600:
                continue
            out.append({"pattern_id": p["pattern_id"],
                        "text": "إشعار من {} — {}".format(sender, action.get("say", "أفتحه؟")),
                        "action": action})
    return out


def mark_triggered(pattern_id):
    init()
    with DB_CONN() as c:
        c.execute("UPDATE proactive_patterns SET last_triggered_at = ? WHERE pattern_id = ?",
                  (time.time(), int(pattern_id)))


def record_decision(pattern_id, accepted):
    """
    عدادات القبول/الرفض (11.3): 3 رفض متتالية → تعطيل تلقائي؛
    3 قبول → اقتراح الترقية إلى تنفيذ تلقائي (يقرره المستخدم بـ --patterns auto).
    """
    init()
    with DB_CONN() as c:
        col = "user_accepted_count" if accepted else "user_rejected_count"
        other = "user_rejected_count" if accepted else "user_accepted_count"
        c.execute(
            "UPDATE proactive_patterns SET {} = {} + 1, {} = 0 WHERE pattern_id = ?".format(
                col, col, other),
            (int(pattern_id),))
        row = c.execute(
            "SELECT user_accepted_count, user_rejected_count, suggested_action, enabled "
            "FROM proactive_patterns WHERE pattern_id = ?", (int(pattern_id),)).fetchone()
        if not row:
            return "غير موجود"
        oks, rejects, action_json, enabled = row
        if rejects >= _DISABLE_AFTER_REJECTS:
            c.execute("UPDATE proactive_patterns SET enabled = 0 WHERE pattern_id = ?",
                      (int(pattern_id),))
            return "عُطّل النمط تلقائياً (رفضته 3 مرات متتالية)"
        if oks >= _AUTO_AFTER_ACCEPTS:
            action = json.loads(action_json or "{}")
            if not action.get("auto_execute"):
                return ("وافقت 3 مرات — فعّل التنفيذ التلقائي بـ: "
                        "python eiko.py --patterns auto {}".format(pattern_id))
        return "سُجّل القرار"


def set_auto(pattern_id, on=True):
    """ترقية النمط إلى تنفيذ تلقائي بعد موافقة المستخدم الصريحة."""
    init()
    with DB_CONN() as c:
        row = c.execute("SELECT suggested_action FROM proactive_patterns WHERE pattern_id = ?",
                        (int(pattern_id),)).fetchone()
        if not row:
            return False
        action = json.loads(row[0] or "{}")
        action["auto_execute"] = bool(on)
        c.execute("UPDATE proactive_patterns SET suggested_action = ?, enabled = 1 "
                  "WHERE pattern_id = ?",
                  (json.dumps(action, ensure_ascii=False), int(pattern_id)))
    return True


def set_enabled(pattern_id, enabled):
    init()
    with DB_CONN() as c:
        c.execute("UPDATE proactive_patterns SET enabled = ? WHERE pattern_id = ?",
                  (1 if enabled else 0, int(pattern_id)))
    return True


# ================= الإجراءات المجدولة (11.4) =================

def add_scheduled_action(cron_expr, program, enabled=True):
    """جدولة فعل: 'HH:MM' يومياً أو 'كل N دقيقة' — program: {command: نص الأمر}."""
    init()
    with DB_CONN() as c:
        c.execute(
            "INSERT INTO scheduled_actions (cron_expr, action_program, enabled) "
            "VALUES (?,?,?)",
            (str(cron_expr), json.dumps(program or {}, ensure_ascii=False),
             1 if enabled else 0))
    return True


def due_scheduled_actions(now_struct=None):
    """الأفعال المستحقة الآن (لم تُنفذ في هذا اليوم/الدقيقة)"""
    init()
    now = now_struct or time.localtime()
    out = []
    with DB_CONN() as c:
        rows = c.execute(
            "SELECT action_id, cron_expr, action_program, enabled, last_run "
            "FROM scheduled_actions").fetchall()
    for action_id, cron_expr, program_json, enabled, last_run in rows:
        if not enabled:
            continue
        try:
            program = json.loads(program_json or "{}")
        except Exception:
            continue
        cron = str(cron_expr or "").strip()
        due_now = False
        if cron.startswith("كل"):
            try:
                minutes = int("".join(ch for ch in cron if ch.isdigit()) or "30")
            except ValueError:
                minutes = 30
            due_now = (time.time() - float(last_run or 0)) >= minutes * 60
        else:
            try:
                hh, mm = cron.split(":")
                want = int(hh) * 60 + int(mm)
                last_lt = time.localtime(float(last_run or 0))
                same_minute = (last_lt.tm_hour * 60 + last_lt.tm_min) == want and \
                    last_lt.tm_yday == now.tm_yday
                now_min = now.tm_hour * 60 + now.tm_min
                due_now = (now_min == want) and not same_minute
            except Exception:
                due_now = False
        if due_now:
            out.append({"action_id": action_id, "program": program})
    return out


def mark_run(action_id):
    init()
    with DB_CONN() as c:
        c.execute("UPDATE scheduled_actions SET last_run = ? WHERE action_id = ?",
                  (time.time(), int(action_id)))


def scheduled_list():
    init()
    with DB_CONN() as c:
        rows = c.execute(
            "SELECT action_id, cron_expr, action_program, enabled, last_run "
            "FROM scheduled_actions ORDER BY action_id").fetchall()
    return [dict(zip(("action_id", "cron_expr", "action_program", "enabled", "last_run"), r))
            for r in rows]


# ================= عرض وإدارة --patterns =================

def print_patterns():
    print("أنماط الاستباقية (v2 — القسم 11):")
    rows = patterns_list()
    if not rows:
        print("  لا أنماط بعد — يكتشفها إيكو تلقائياً من عاداتك، أو أضف يدوياً من proactive.py")
    for p in rows:
        trig = p["trigger"] or {}
        state = "مفعّل" if p["enabled"] else "معطّل"
        auto = " (تنفيذ تلقائي)" if (p["suggested_action"] or {}).get("auto_execute") else ""
        extra = ""
        if p["type"] == "time_based":
            extra = "الوقت {} — {}".format(trig.get("time"), trig.get("skill", ""))
        elif p["type"] == "event_based":
            extra = "إشعار من {}".format(trig.get("notification_from", ""))
        print("  #{} [{}] {} {} — قبول {} / رفض {}{}".format(
            p["pattern_id"], state, p["type"], extra,
            p["user_accepted_count"], p["user_rejected_count"], auto))
    print("إدارة: --patterns enable|disable|auto <id> (من eiko.py)")
    sched = scheduled_list()
    if sched:
        print("إجراءات مجدولة:")
        for s in sched:
            print("  #{} [{}] {} — {}".format(
                s["action_id"], "مفعّل" if s["enabled"] else "معطّل",
                s["cron_expr"], (s["action_program"] or {}).get("command", "")[:40]))
