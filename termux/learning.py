# -*- coding: utf-8 -*-
"""
ذاكرة إيكو (الطبقة أ — أسرع طبقة):
- حفظ المهام الناجحة في SQLite (مع كلمات مفتاحية وإحداثيات نسبية للخطوات).
- عند ورود أمر جديد: مطابقة عبر matcher/ (تطبيع + fuzzy + embeddings اختياري)
  وإن وجدت مهمة مشابهة ≥ الحد تُعاد خطواتها فوراً بلا نموذج إطلاقاً (< 50ms).
- تتبع إحصائيات كل مهمة (مرات التشغيل/النجاح) وترقية المهام الموثوقة
  (نجاح > 95% بعد 10 مرات — عبر pattern_detector).
"""
import json
import os
import sqlite3
import time

import paths
from matcher import similarity as _sim
from matcher.normalize import normalize, keywords as _keywords

DB_PATH = paths.TASKS_DB


def _conn():
    paths.ensure_dirs()
    return sqlite3.connect(DB_PATH)


def init():
    """إنشاء جدول المهام إن لم يكن موجوداً + ترقية قواعد الإصدار الأول"""
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                command TEXT NOT NULL,
                keywords TEXT DEFAULT '',
                actions TEXT NOT NULL,
                success INTEGER NOT NULL,
                app TEXT DEFAULT '',
                screen_w INTEGER DEFAULT 0,
                screen_h INTEGER DEFAULT 0,
                run_count INTEGER DEFAULT 0,
                success_count INTEGER DEFAULT 0,
                trusted INTEGER DEFAULT 0,
                created REAL DEFAULT 0
            )"""
        )
        # الميزة 7 — سجل الانعكاس: فشل مهمة → سبب → إصلاح مقترح
        c.execute(
            """CREATE TABLE IF NOT EXISTS reflections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id INTEGER,
                command TEXT DEFAULT '',
                failure_reason TEXT DEFAULT '',
                suggested_fix TEXT DEFAULT '',
                ts REAL DEFAULT 0
            )"""
        )
        # ترقية قاعدة بيانات أُنشئت بإصدار سابق من إيكو — دون فقدان أي بيانات
        for col, decl in (
            ("keywords", "TEXT DEFAULT ''"),
            ("screen_w", "INTEGER DEFAULT 0"),
            ("screen_h", "INTEGER DEFAULT 0"),
            ("run_count", "INTEGER DEFAULT 0"),
            ("success_count", "INTEGER DEFAULT 0"),
            ("trusted", "INTEGER DEFAULT 0"),
        ):
            try:
                c.execute("ALTER TABLE tasks ADD COLUMN {} {}".format(col, decl))
            except sqlite3.OperationalError:
                pass  # العمود موجود أصلاً


def _enrich_actions(actions, screen_size):
    """
    إضافة الإحداثيات النسبية (rel) لكل خطوة نقر — ليُعاد حسابها
    على أي دقة شاشة لاحقاً (fallback الموقع النسبي في executor).
    """
    w, h = (screen_size or (0, 0))
    actions = [dict(step) for step in actions]
    if w and h:
        for step in actions:
            args = step.get("args") or {}
            if step.get("action") in ("tap", "long_click") and "x" in args and "y" in args:
                step["rel"] = {
                    "rx": round(float(args["x"]) / w, 4),
                    "ry": round(float(args["y"]) / h, 4),
                }
    return actions


def save(command, actions, success, app="", screen_size=None):
    """
    حفظ/تحديث مهمة في الذاكرة.
    - إن وجدت مهمة مطابقة (تطبيع واحد): تُحدَّث إحصاءاتها وتُستبدل خطواتها عند النجاح.
    - إن كانت جديدة: تُدرج مع كلماتها المفتاحية وإحداثيات نسبية.
    """
    init()
    actions = _enrich_actions(actions, screen_size)
    n = normalize(command)
    with _conn() as c:
        row = c.execute(
            "SELECT id, run_count, success_count FROM tasks WHERE command = ?", (n,)
        ).fetchone()
        if row:
            task_id, runs, oks = row
            runs += 1
            oks += 1 if success else 0
            if success:
                c.execute(
                    "UPDATE tasks SET actions=?, success=1, app=?, run_count=?, success_count=? WHERE id=?",
                    (json.dumps(actions, ensure_ascii=False), app, runs, oks, task_id),
                )
            else:
                c.execute(
                    "UPDATE tasks SET run_count=?, success_count=? WHERE id=?",
                    (runs, oks, task_id),
                )
        else:
            c.execute(
                """INSERT INTO tasks
                   (command, keywords, actions, success, app, screen_w, screen_h,
                    run_count, success_count, trusted, created)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    command,
                    " ".join(_keywords(command)),
                    json.dumps(actions, ensure_ascii=False),
                    1 if success else 0,
                    app,
                    (screen_size or (0, 0))[0],
                    (screen_size or (0, 0))[1],
                    1,
                    1 if success else 0,
                    0,
                    time.time(),
                ),
            )


def find_similar(command, min_similarity=0.85):
    """
    البحث عن أقرب مهمة محفوظة ناجحة تشبه الأمر الجديد (الخطوة 4):
    1) تطبيع + fuzzy على النص الكامل وعلى الكلمات المفتاحية.
    2) إن وُفرت embeddings: دفعة ثانية دلالية عند ضعف المطابقة النصية.
    يرجع (المهمة أو None, نسبة التشابه).
    """
    init()
    n = normalize(command)
    if not n:
        return None, 0.0
    with _conn() as c:
        rows = c.execute(
            "SELECT id, command, actions, keywords, trusted FROM tasks WHERE success = 1 ORDER BY id DESC"
        ).fetchall()

    best, best_ratio = None, 0.0
    for row in rows:
        ratio = _sim(command, row[1])
        # مطابقة الكلمات المفتاحية: إذا تطابقت كلمات هوية المهمة فرفع الدرجة
        kws = (row[3] or "").split()
        if kws:
            cmd_kws = set(_keywords(command))
            hit = cmd_kws & set(kws)
            if hit:
                kw_ratio = len(hit) / max(1, len(set(kws)))
                ratio = max(ratio, 0.5 + 0.5 * kw_ratio)
        if ratio > best_ratio:
            best_ratio = ratio
            best = {
                "id": row[0],
                "command": row[1],
                "actions": json.loads(row[2]),
                "keywords": kws,
                "trusted": bool(row[4]),
            }

    # دفعة دلالية اختيارية إن كانت المطابقة النصية دون الحد وembeddings متاحة
    if best is None or best_ratio < min_similarity:
        try:
            from matcher import embeddings
            if embeddings.available() and rows:
                scores = embeddings.similarity(command, [r[1] for r in rows])
                if scores:
                    import math
                    top = max(range(len(scores)), key=lambda i: scores[i])
                    semantic = float(scores[top])
                    if semantic >= min_similarity and semantic > best_ratio:
                        row = rows[top]
                        best = {
                            "id": row[0],
                            "command": row[1],
                            "actions": json.loads(row[2]),
                            "keywords": (row[3] or "").split(),
                            "trusted": bool(row[4]),
                        }
                        best_ratio = max(best_ratio, semantic)
        except Exception:
            pass  # الـ embeddings لا تعطل المطابقة أبداً

    if best is not None and best_ratio >= min_similarity:
        return best, best_ratio
    return None, best_ratio


def record_run(task_id, ok):
    """تسجيل محاولة إعادة تشغيل مهمة محفوظة (لحساب نسبة النجاح والموثوقية)"""
    with _conn() as c:
        c.execute(
            "UPDATE tasks SET run_count = run_count + 1, success_count = success_count + ? WHERE id = ?",
            (1 if ok else 0, task_id),
        )


def mark_trusted_if_eligible(task_id, min_runs=10, min_rate=0.95):
    """
    ترقية المهمة إلى «موثوقة» إذا: نجاح > 95% بعد 10 مرات (الخطوة 6).
    يرجع True إذا رُقّيت الآن.
    """
    with _conn() as c:
        row = c.execute(
            "SELECT run_count, success_count, trusted FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if not row:
            return False
        runs, oks, trusted = row
        if not trusted and runs >= min_runs and oks / max(1, runs) > min_rate:
            c.execute("UPDATE tasks SET trusted = 1 WHERE id = ?", (task_id,))
            return True
    return False


def add_reflection(command, failure_reason, suggested_fix=""):
    """
    الميزة 7 — سجل انعكاس بعد فشل: سبب الفشل والإصلاح المقترح، مع ربط
    مهمة موجودة بمعرفها إن وُجدت (وإلا الأمر وحده كي تُسترجع بالمشابهة).
    """
    init()
    n = normalize(command)
    if not n:
        return False
    with _conn() as c:
        row = c.execute("SELECT id FROM tasks WHERE command = ?", (n,)).fetchone()
        c.execute(
            "INSERT INTO reflections (task_id, command, failure_reason, suggested_fix, ts) "
            "VALUES (?,?,?,?,?)",
            (row[0] if row else None, n,
             str(failure_reason or "")[:500], str(suggested_fix or "")[:500],
             time.time()))
    return True


def get_reflection_suggestions(command, min_similarity=0.75, limit=3):
    """
    الميزة 7 — استرجاع دروس الفشل لأمر مشابه (تُعرض وتُمرّر للتخطيط قبل
    البدء): آخر 200 انعكاس، مشابهة نصية بالكلمات المفتاحية أو التطابق.
    """
    init()
    n = normalize(command)
    if not n:
        return []
    with _conn() as c:
        rows = c.execute(
            "SELECT command, failure_reason, suggested_fix FROM reflections "
            "ORDER BY id DESC LIMIT 200").fetchall()
    out = []
    for cmd, reason, fix in rows:
        sim = _sim(n, cmd)
        if sim < min_similarity and n not in cmd and cmd not in n:
            continue
        piece = "فشل سابق مشابه: {}".format(reason or "سبب غير مسجل")
        if fix:
            piece += " — جرّب: {}".format(fix)
        out.append(piece)
        if len(out) >= max(1, int(limit)):
            break
    return out


def reflections_count():
    """عدد الانعكاسات المسجلة (يُعرض في --stats)"""
    init()
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM reflections").fetchone()[0]


def set_trusted(command, trusted=True):
    """تعيين حالة الثقة يدوياً (يستخدمها intensive_trainer بعد التدريب المكثف)"""
    init()
    n = normalize(command)
    with _conn() as c:
        c.execute("UPDATE tasks SET trusted = ? WHERE command = ?", (1 if trusted else 0, n))


def stats():
    """إحصائيات الذاكرة — تُعرض بـ: python eiko.py --stats"""
    init()
    with _conn() as c:
        total = c.execute("SELECT COUNT(*) FROM tasks").fetchone()[0]
        ok = c.execute("SELECT COUNT(*) FROM tasks WHERE success=1").fetchone()[0]
        trusted = c.execute("SELECT COUNT(*) FROM tasks WHERE trusted=1").fetchone()[0]
        reflections = c.execute("SELECT COUNT(*) FROM reflections").fetchone()[0]
        apps = c.execute(
            "SELECT app, COUNT(*) FROM tasks WHERE success=1 GROUP BY app ORDER BY 2 DESC LIMIT 10"
        ).fetchall()
    return {
        "total": total,
        "successful": ok,
        "trusted": trusted,
        # الميزة 7 — دروس الفشل المسجلة
        "reflections": reflections,
        "top_apps": [{"app": a, "count": n} for a, n in apps],
        # v2 القسم 7 — نظام المهارات
        "skills": skills_stats(),
    }


# ================= v2 القسم 7 — نظام المهارات القابل للتبلور =================
# جدول skills: بعد كل مهمة ناجحة لا نحفظ مساراً ثابتاً فقط (جدول tasks) بل نجرّد
# «مهارة» بالنية والمعاملات، ونعطيها برنامج تنفيذ وكيلياً (AEP). إذا وصلت
# success_rate >= 0.90 وsuccess_count >= 5 تتبلور: تنفَّذ من المستوى 0 بلا أي
# نموذج (0 token) في < 50ms (performance layer: crystallized_skill).

# شكل معاملات كل مهارة معروفة (لهوية المهارة — القيم تتغير كل استخدام)
SKILL_PARAM_KEYS = {
    "call": ("target",),
    "send_whatsapp": ("recipient", "message"),
    "send_sms": ("recipient", "message"),
    "open_app": ("app",),
    "open_url": ("url",),
    "share_text": ("text",),
}

# برامج التنفيذ الوكيلية (AEP) لكل مهارة — القسم 7.3:
# preconditions + steps (كل خطوة action/args/on_failure) + fallback
# {{المفتاح}} يُعوّض من معاملات الأمر الحالي وقت التنفيذ (لا قيم محفوظة).
PROGRAM_TEMPLATES = {
    "call": {
        "preconditions": ["contact_or_number"],
        "steps": [
            {"action": "resolve_contact", "args": {"name": "{{target}}"}, "on_failure": "fail"},
            {"action": "execute_call", "args": {"number": "{{resolved_number}}"}},
        ],
        "fallback": "tree",
    },
    "send_whatsapp": {
        "preconditions": ["whatsapp_installed", "contact_or_number"],
        "steps": [
            {"action": "resolve_contact", "args": {"name": "{{recipient}}"}, "on_failure": "fail"},
            {"action": "execute_whatsapp", "args": {"number": "{{resolved_number}}",
                                                    "message": "{{message}}"}},
        ],
        "fallback": "tree",
    },
    "send_sms": {
        "preconditions": ["contact_or_number"],
        "steps": [
            {"action": "resolve_contact", "args": {"name": "{{recipient}}"}, "on_failure": "fail"},
            {"action": "execute_sms", "args": {"number": "{{resolved_number}}",
                                               "message": "{{message}}"}},
        ],
        "fallback": "tree",
    },
    "open_app": {
        "preconditions": [],
        "steps": [
            {"action": "execute_open_app", "args": {"name": "{{app}}"}},
        ],
        "fallback": "tree",
    },
    "open_url": {
        "preconditions": [],
        "steps": [
            {"action": "execute_open_url", "args": {"url": "{{url}}"}},
        ],
        "fallback": "tree",
    },
    "share_text": {
        "preconditions": [],
        "steps": [
            {"action": "execute_share_text", "args": {"text": "{{text}}"}},
        ],
        "fallback": "tree",
    },
}

# عتبات التبلور والعزل (قابلة للتغيير من config: features.skills)
CRYSTALLIZE_MIN_RATE = 0.90
CRYSTALLIZE_MIN_COUNT = 5
QUARANTINE_CONSECUTIVE_FAILS = 3


def init_skills():
    """إنشاء جدول المهارات + أعمدة الانعكاس الموسعة (توافق مع قواعد قديمة)"""
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS skills (
                skill_id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                intent_pattern TEXT DEFAULT '',
                parameters TEXT DEFAULT '{}',
                execution_program TEXT DEFAULT '{}',
                success_count INTEGER DEFAULT 0,
                fail_count INTEGER DEFAULT 0,
                success_rate REAL DEFAULT 0.0,
                energy REAL DEFAULT 1.0,
                crystallized INTEGER DEFAULT 0,
                quarantined INTEGER DEFAULT 0,
                created_at REAL DEFAULT 0,
                last_used_at REAL DEFAULT 0
            )"""
        )
        c.execute("CREATE INDEX IF NOT EXISTS idx_skills_name ON skills(name)")
        # القسم 8 — انعكاسات موسعة: مهارة وخطوة فاشلة وتطبيق مقترح
        for col, decl in (
            ("skill_id", "INTEGER"),
            ("failed_step", "TEXT DEFAULT ''"),
            ("fix_json", "TEXT DEFAULT '{}'"),
            ("applied", "INTEGER DEFAULT 0"),
        ):
            try:
                c.execute("ALTER TABLE reflections ADD COLUMN {} {}".format(col, decl))
            except sqlite3.OperationalError:
                pass  # العمود موجود أصلاً


def abstract_skill(task):
    """
    تجريد أمر إلى (name, parameters) — دالة نقية بلا هاتف:
    «أرسل واتساب لأحمد: وصلت» → ("send_whatsapp", {"recipient":"أحمد","message":"وصلت"})
    يرجع (None, None) إن لم يكن الأمر قابلاً للتجريد.
    """
    try:
        import deep_links
        parsed = deep_links.parse(task)
        if parsed:
            kind, args = parsed["kind"], parsed.get("args", {})
            if kind == "call":
                return "call", {"target": args.get("target", "")}
            if kind == "whatsapp":
                return "send_whatsapp", {"recipient": args.get("recipient", ""),
                                         "message": args.get("message", "")}
            if kind == "sms":
                return "send_sms", {"recipient": args.get("recipient", ""),
                                    "message": args.get("message", "")}
            if kind == "open_url":
                return "open_url", {"url": args.get("url", "")}
            if kind == "share":
                return "share_text", {"text": args.get("text", "")}
    except Exception:
        pass
    # «افتح تطبيق X» عبر نوايا planner — فقط لفتح التطبيقات (ليست روابط)
    try:
        import planner
        intents = planner.parse_steps(task)
        if intents and len(intents) == 1 and intents[0].get("intent") == "open" \
                and intents[0].get("value"):
            return "open_app", {"app": intents[0]["value"]}
    except Exception:
        pass
    return None, None


def _param_shape(parameters):
    """مفاتيح المعاملات مرتبة أبجدياً — هوية شكل المهارة"""
    return tuple(sorted((parameters or {}).keys()))


def find_skill(name, parameters=None):
    """
    البحث عن مهارة بنفس الاسم وشكل المعاملات (غير معزولة):
    يرجع صف المهارة dict أو None.
    """
    init_skills()
    shape = _param_shape(parameters if parameters is not None
                         else dict.fromkeys(SKILL_PARAM_KEYS.get(name, ()), ""))
    with _conn() as c:
        rows = c.execute(
            "SELECT * FROM skills WHERE name = ? AND quarantined = 0", (name,)).fetchall()
    cols = ["skill_id", "name", "intent_pattern", "parameters", "execution_program",
            "success_count", "fail_count", "success_rate", "energy",
            "crystallized", "quarantined", "created_at", "last_used_at"]
    for row in rows:
        d = dict(zip(cols, row))
        if _param_shape(json.loads(d.get("parameters") or "{}")) == shape:
            return d
    return None


def get_skill(skill_id):
    """صف مهارة بمعرفها (لإدارة --unquarantine)"""
    init_skills()
    with _conn() as c:
        row = c.execute("SELECT * FROM skills WHERE skill_id = ?", (int(skill_id),)).fetchone()
    if not row:
        return None
    cols = ["skill_id", "name", "intent_pattern", "parameters", "execution_program",
            "success_count", "fail_count", "success_rate", "energy",
            "crystallized", "quarantined", "created_at", "last_used_at"]
    return dict(zip(cols, row))


def upsert_skill(name, parameters, executed=None):
    """
    إدراج/تحديث مهارة بعد مهمة ناجحة:
    - موجودة بنفس الاسم والشكل → يُحفظ برنامجها إن كانت أول نجاح لها.
    - جديدة → تُدرج ببرنامج AEP القالب المعروف لاسمها.
    يرجع صف المهارة المحدّث.
    """
    init_skills()
    now = time.time()
    program = PROGRAM_TEMPLATES.get(name)
    if not program:
        return None  # مهارة بلا برنامج معروف — لا تُخزَّن (مسار شجرة العناصر يكفي)
    existing = find_skill(name, parameters)
    with _conn() as c:
        if existing:
            c.execute(
                "UPDATE skills SET execution_program = ?, last_used_at = ? WHERE skill_id = ?",
                (json.dumps(program, ensure_ascii=False), now, existing["skill_id"]))
        else:
            c.execute(
                """INSERT INTO skills
                   (name, intent_pattern, parameters, execution_program,
                    success_count, fail_count, success_rate, energy,
                    crystallized, quarantined, created_at, last_used_at)
                   VALUES (?,?,?,?,0,0,0.0,1.0,0,0,?,?)""",
                (name, name, json.dumps(parameters or {}, ensure_ascii=False),
                 json.dumps(program, ensure_ascii=False), now, now))
    return find_skill(name, parameters)


def record_skill_result(skill_id, ok):
    """
    تسجيل نتيجة استخدام مهارة: تحديث العدادات والمعدل وlast_used_at،
    ثم فحص التبلور (نجاح >= 0.90 و >= 5) والعزل (3 فشل متتالية).
    يرجع قائمة أحداث نصية (تبلورت/عُزلت) للعرض.
    """
    init_skills()
    events = []
    with _conn() as c:
        row = c.execute(
            "SELECT success_count, fail_count FROM skills WHERE skill_id = ?",
            (int(skill_id),)).fetchone()
        if not row:
            return events
        oks, fails = row
        oks += 1 if ok else 0
        fails += 0 if ok else 1
        rate = oks / float(oks + fails) if (oks + fails) else 0.0
        c.execute(
            "UPDATE skills SET success_count=?, fail_count=?, success_rate=?, last_used_at=? "
            "WHERE skill_id=?",
            (oks, fails, round(rate, 3), time.time(), int(skill_id)))
        cry = c.execute("SELECT crystallized, quarantined FROM skills WHERE skill_id=?",
                        (int(skill_id),)).fetchone()
        if not cry[1]:  # لا تبلور لمعزولة
            if not cry[0] and rate >= CRYSTALLIZE_MIN_RATE and oks >= CRYSTALLIZE_MIN_COUNT:
                c.execute("UPDATE skills SET crystallized = 1 WHERE skill_id = ?", (int(skill_id),))
                events.append("crystallized")
            # العزل: 3 فشل متتالية (عمود success_rate لا يكفي — نقرأ سجل الفشل المتتابع
            # من جدول reflections على نفس المهارة بعد تطبيق الاقتراح)
        return events


def observe_task(task, result, executed=None):
    """
    القسم 7.2 — نقطة التجريد المركزية بعد كل مهمة (تناديها eiko.run_task):
    ناجحة → upsert + عدّ نجاح (+ فحص تبلور). فاشلة → عدّ فشل (+ فحص عزل).
    """
    try:
        name, parameters = abstract_skill(task)
    except Exception:
        return None
    if not name:
        return None
    ok = bool((result or {}).get("success"))
    if ok:
        skill = upsert_skill(name, parameters, executed or (result or {}).get("steps"))
        if skill:
            record_skill_result(skill["skill_id"], True)
            return skill
        return None
    # فشل: إن وُجدت مهارة بهذا الاسم عدّ فشلها (لا ننشئ مهارة من فشل)
    skill = find_skill(name, parameters)
    if skill:
        record_skill_result(skill["skill_id"], False)
        quarantine_after_failures(skill["skill_id"])
    return skill


def quarantined_skills():
    """المهارات المعزولة — تُعرض بـ: python eiko.py --quarantined"""
    init_skills()
    with _conn() as c:
        rows = c.execute(
            "SELECT skill_id, name, success_count, fail_count, success_rate "
            "FROM skills WHERE quarantined = 1 ORDER BY skill_id").fetchall()
    return [dict(zip(("skill_id", "name", "success_count", "fail_count", "success_rate"),
                     r)) for r in rows]


def unquarantine(skill_id):
    """
    إعادة تفعيل مهارة معزولة بعد المراجعة: --unquarantine <skill_id>
    يصفر عدادات الفشل ويطلقها للتنفيذ (التبلور يُفحص مجدداً عند النجاح).
    """
    init_skills()
    with _conn() as c:
        c.execute(
            "UPDATE skills SET quarantined = 0, fail_count = 0, success_count = 0, "
            "success_rate = 0.0, crystallized = 0 WHERE skill_id = ?", (int(skill_id),))
    return True


def skills_stats():
    """إحصائيات المهارات لـ --stats"""
    init_skills()
    with _conn() as c:
        total = c.execute("SELECT COUNT(*) FROM skills").fetchone()[0]
        cry = c.execute("SELECT COUNT(*) FROM skills WHERE crystallized=1").fetchone()[0]
        q = c.execute("SELECT COUNT(*) FROM skills WHERE quarantined=1").fetchone()[0]
        top = c.execute(
            "SELECT name, success_count, fail_count, success_rate, crystallized "
            "FROM skills ORDER BY success_count DESC LIMIT 10").fetchall()
    return {
        "total": total, "crystallized": cry, "quarantined": q,
        "top": [dict(zip(("name", "success_count", "fail_count", "success_rate",
                          "crystallized"), r)) for r in top],
    }


def crystallized_skill_names():
    """أسماء المهارات المتبلورة (يستعملها router والمستوى 0)"""
    init_skills()
    with _conn() as c:
        return [r[0] for r in c.execute(
            "SELECT name FROM skills WHERE crystallized=1 AND quarantined=0").fetchall()]


# ================= v2 القسم 8 — حلقة الانعكاس الموسعة =================
# تصنيف أسباب الفشل إلى إصلاحات مقترحة بالقواعد (قاعدة 8.2) ثم تطبيق تلقائي
# عند تكرار نفس السبب 3 مرات على نفس المهارة (8.3) والعزل بعدها.

_FIX_RULES = [
    ("element_not_found", ["لم يُوجد العنصر", "لم يجد العنصر", "element", "لم يُوجد"],
     "استخدم رابطاً عميقاً (Deep Link) بدلاً من النقر، أو أعد فحص شجرة العناصر"),
    ("permission_denied", ["إذن", "صلاحية", "ممنوح", "permission", "security"],
     "اطلب الإذن من المستخدم من شاشة الجاهزية قبل إعادة المحاولة"),
    ("contact_not_found", ["لم أجد", "جهة اتصال", "الاسم ملتبس", "contact"],
     "اطلب من المستخدم رقم الاسم مباشرة — لا تخمين"),
    ("deep_link_failed", ["رابط عميق", "wa.me", "deep link", "تعذر فتح الرابط", "تعذر التنفيذ"],
     "جرّب المسار البديل: شجرة العناصر (tree fallback)"),
    ("precondition_failed", ["شرط مسبق", "precondition", "واتساب مثبت", "مثبت"],
     "تحقق من الشرط المسبق أولاً (تطبيق مثبت/إذن ممنوح) قبل الخطوة"),
]


def classify_failure(reason):
    """تصنيف نص سبب الفشل إلى فئة قواعد (دالة نقية)"""
    r = str(reason or "")
    low = r.lower()
    for category, keys, _fix in _FIX_RULES:
        if any(k.lower() in low for k in keys):
            return category
    return "unknown"


def suggest_fix(reason):
    """الإصلاح المقترح لسبب فشل — قواعد 8.2 (دالة نقية)"""
    category = classify_failure(reason)
    for cat, _keys, fix in _FIX_RULES:
        if cat == category:
            return fix
    if category == "unknown":
        return "أعد المحاولة بأسلوب مختلف أو علّم المهمة بوضع العرض"
    return ""


def record_reflection(task, failure_reason, failed_step="", skill_id=None):
    """
    القسم 8.1/8.2 — تسجيل انعكاس بعد فشل (يرقّى القديم add_reflection):
    سبب مصنّف + إصلاح مقترح + الخطوة الفاشلة + ربط المهارة.
    """
    init_skills()
    init()
    n = normalize(task or "")
    if not n:
        return False
    if skill_id is None:
        try:
            name, _params = abstract_skill(task)
            if name:
                sk = find_skill(name)
                skill_id = sk["skill_id"] if sk else None
        except Exception:
            skill_id = None
    reason = str(failure_reason or "سبب غير مسجل")[:500]
    fix = suggest_fix(reason)
    with _conn() as c:
        row = c.execute("SELECT id FROM tasks WHERE command = ?", (n,)).fetchone()
        c.execute(
            """INSERT INTO reflections
               (task_id, command, failure_reason, suggested_fix, ts,
                skill_id, failed_step, fix_json, applied)
               VALUES (?,?,?,?,?,?,?,?,0)""",
            (row[0] if row else None, n, reason, fix, time.time(),
             skill_id, str(failed_step or "")[:200],
             json.dumps({"category": classify_failure(reason)}, ensure_ascii=False)))
    return True


def auto_apply_reflections():
    """
    القسم 8.3 — تطبيق تلقائي: نفس failure_reason 3 مرات على نفس المهارة →
    عدّل execution_program (أضف خطوة ensure قبل الخطوة الفاشلة) وعلّم applied=1.
    يرجع قائمة نصية بالتعديلات المطبقة (تُعرض في --stats).
    """
    init_skills()
    with _conn() as c:
        rows = c.execute(
            """SELECT skill_id, failure_reason, failed_step, suggested_fix
               FROM reflections WHERE skill_id IS NOT NULL AND applied = 0
               GROUP BY skill_id, failure_reason HAVING COUNT(*) >= 3"""
        ).fetchall()
    applied = []
    for skill_id, reason, step, fix in rows:
        category = classify_failure(reason)
        sk = get_skill(skill_id)
        if not sk:
            continue
        try:
            program = json.loads(sk.get("execution_program") or "{}")
        except Exception:
            program = {}
        steps = program.get("steps") or []
        ensure = None
        if category == "permission_denied":
            ensure = {"action": "ensure_permission", "args": {"reason": reason},
                      "on_failure": "fail"}
        elif category == "contact_not_found":
            ensure = {"action": "resolve_contact_or_ask", "args": {}, "on_failure": "fail"}
        elif category == "element_not_found":
            ensure = {"action": "ensure_deep_link", "args": {}, "on_failure": "continue"}
        elif category == "deep_link_failed":
            # اجعل المسار البديل شجرة العناصر صريحاً
            program["fallback"] = "tree"
        if ensure is not None:
            # أدرج قبل الخطوة الفاشلة إن عرفنا فهرسها، وإلا في المقدمة
            idx = 0
            for i, st in enumerate(steps):
                if str(step) and str(step) in str(st.get("action", "")):
                    idx = max(0, i)
                    break
            steps.insert(idx, ensure)
            program["steps"] = steps
        with _conn() as c:
            c.execute("UPDATE skills SET execution_program = ? WHERE skill_id = ?",
                      (json.dumps(program, ensure_ascii=False), int(skill_id)))
            c.execute(
                "UPDATE reflections SET applied = 1 WHERE skill_id = ? AND failure_reason = ?",
                (int(skill_id), reason))
        applied.append("مهارة {}: طُبّق اقتراح «{}» على برنامجها".format(
            sk.get("name"), fix or reason))
    return applied


def quarantine_after_failures(skill_id):
    """
    القسم 13.3 — عزل: فشلت المهارة 3 مرات متتالية بعد تطبيق اقتراح انعكاس →
    quarantined = 1 (لا تُستدعى تلقائياً — تُعرض في --quarantined).
    """
    init_skills()
    with _conn() as c:
        row = c.execute(
            "SELECT quarantined FROM skills WHERE skill_id = ?", (int(skill_id),)).fetchone()
        if not row or row[0]:
            return False
        applied_fix = c.execute(
            "SELECT COUNT(*) FROM reflections WHERE skill_id = ? AND applied = 1",
            (int(skill_id),)).fetchone()[0]
        if not applied_fix:
            return False  # لم يطبّق أي اقتراح بعد — التدرّج أولاً
        # آخر 3 انعكاسات للمهارة كلها فشل متتابع؟ (لا نجاح مسجل بينها)
        fails = c.execute(
            "SELECT failure_reason FROM reflections WHERE skill_id = ? "
            "ORDER BY id DESC LIMIT 3", (int(skill_id),)).fetchall()
        if len(fails) >= QUARANTINE_CONSECUTIVE_FAILS:
            c.execute("UPDATE skills SET quarantined = 1 WHERE skill_id = ?",
                      (int(skill_id),))
            return True
    return False


def reflection_stats():
    """إحصاءات الانعكاس للعرض (تطبيقات مطبقة وغير مطبقة)"""
    init_skills()
    with _conn() as c:
        applied = c.execute("SELECT COUNT(*) FROM reflections WHERE applied=1").fetchone()[0]
        total = c.execute("SELECT COUNT(*) FROM reflections").fetchone()[0]
    return {"total": total, "applied": applied}

