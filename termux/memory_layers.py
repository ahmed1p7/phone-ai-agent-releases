# -*- coding: utf-8 -*-
"""
v2 القسم 9 — الذاكرة متعددة الطبقات مع النسيان والتحصين:
  - working_memory  : مؤقتة، تنتهي صلاحيتها بعد المهمة أو دقائق (TTL).
  - episodic_memory : كل تفاعل (أمر/نتيجة/سياق) بطاقة energy تبدأ 1.0.
  - semantic_memory : حقائق مستخلصة عن المستخدم (يفضّل واتساب، يتصل بأحمد عصراً...)
                      تثبت عند confidence >= 0.7 بعد 3 مشاهدات.
  - skills          : في learning.py (القسم 7).

قواعد صارمة:
  - كل الجداول في tasks.db نفسها (learning._conn) — بلا مكتبات جديدة (sqlite3/json).
  - الحقائق والمحادثات لا تخرج من الهاتف إطلاقاً (لا تُرسل لأي نموذج سحابي — قيد 2).
  - السجلات المرتبطة بمهارة متبلورة محصّنة من الحذف (تحصين 9.3).
  - النسيان: decay_worker يخفض energy بنسبة 10% لمن لم يُستخدم 6 ساعات،
    ومن نزلت طاقته تحت 0.2 يُحذف.
  - «الحلم» (9.4): dream_worker يعمل فقط عند (شاحن + WiFi + شاشة مغلقة + بطارية>50%)
    ويقوم بالدمج/التثبيت/اقتراح مهارات/الحذف.
"""
import json
import os
import subprocess
import time

import learning
import paths

DB_CONN = learning._conn  # نفس قاعدة tasks.db

# قيم افتراضية — تُقرأ من config (features/memory) عند توفر security
_DECAY_FACTOR = 0.10
_DECAY_PERIOD_HOURS = 6
_DELETE_BELOW = 0.2
_WM_DEFAULT_TTL = 300.0


def _cfg(section, key, default):
    try:
        import security
        return (security.CONFIG.get(section) or {}).get(key, default)
    except Exception:
        return default


def _enabled():
    """مفتاح features.memory — كل الميزة قابلة للتعطيل من config.json (قيد 6)"""
    return _cfg("features", "memory", True)


# ================= إنشاء الجداول =================

def init():
    with DB_CONN() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS working_memory (
                key TEXT PRIMARY KEY,
                value TEXT DEFAULT '',
                expires_at REAL DEFAULT 0
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS episodic_memory (
                event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                task TEXT DEFAULT '',
                outcome INTEGER DEFAULT 0,
                context TEXT DEFAULT '{}',
                ts REAL DEFAULT 0,
                energy REAL DEFAULT 1.0
            )"""
        )
        c.execute(
            """CREATE TABLE IF NOT EXISTS semantic_memory (
                fact_id INTEGER PRIMARY KEY AUTOINCREMENT,
                subject TEXT DEFAULT '',
                predicate TEXT DEFAULT '',
                object TEXT DEFAULT '',
                confidence REAL DEFAULT 0.45,
                observations INTEGER DEFAULT 1,
                source_event_id INTEGER DEFAULT 0,
                ts REAL DEFAULT 0,
                energy REAL DEFAULT 1.0
            )"""
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_semantic_spo ON semantic_memory(subject, predicate)")


# ================= الذاكرة العاملة (TTL) =================

def wm_set(key, value, ttl=None):
    """تخزين مؤقت — يُمسح تلقائياً بعد المهمة أو انتهاء الصلاحية."""
    init()
    ttl = ttl if ttl is not None else _cfg("memory", "wm_ttl", _WM_DEFAULT_TTL)
    with DB_CONN() as c:
        c.execute(
            "INSERT OR REPLACE INTO working_memory (key, value, expires_at) VALUES (?,?,?)",
            (str(key), json.dumps(value, ensure_ascii=False), time.time() + float(ttl)))


def wm_get(key, default=None):
    init()
    with DB_CONN() as c:
        row = c.execute(
            "SELECT value FROM working_memory WHERE key = ?", (str(key),)).fetchone()
    if not row:
        return default
    try:
        return json.loads(row[0])
    except Exception:
        return default


def wm_clear_expired():
    init()
    with DB_CONN() as c:
        c.execute("DELETE FROM working_memory WHERE expires_at < ?", (time.time(),))


def wm_purge():
    """مسح كامل بعد كل مهمة (9.1: «تُمسح بعد كل مهمة»)"""
    init()
    with DB_CONN() as c:
        c.execute("DELETE FROM working_memory")


# ================= الذاكرة العرضية =================

_MAX_EPISODES = 500


def record_episode(task, result, context=None):
    """
    تسجيل تفاعل كامل (الأمر، النتيجة، السياق/الطبقة). energy=1.0.
    تُستدعى من eiko.run_task بعد كل تنفيذ.
    """
    if not _enabled():
        return None
    init()
    ctx = dict(context or {})
    ctx["layer"] = ctx.get("layer") or (result or {}).get("layer", "")
    with DB_CONN() as c:
        c.execute(
            "INSERT INTO episodic_memory (task, outcome, context, ts, energy) "
            "VALUES (?,?,?,?,1.0)",
            (str(task or "")[:500],
             1 if (result or {}).get("success") else 0,
             json.dumps(ctx, ensure_ascii=False),
             time.time()))
        # سقف الحجم: أبقِ الأحدث/الأعلى طاقة (حذف الأقدم خارج النافذة)
        total = c.execute("SELECT COUNT(*) FROM episodic_memory").fetchone()[0]
        if total > _MAX_EPISODES:
            c.execute(
                "DELETE FROM episodic_memory WHERE event_id IN (SELECT event_id FROM "
                "episodic_memory ORDER BY energy DESC, ts DESC LIMIT -1 OFFSET ?)",
                (_MAX_EPISODES,))
        row = c.execute("SELECT last_insert_rowid()").fetchone()
    return row[0] if row else None


def recent_episodes(limit=20):
    init()
    with DB_CONN() as c:
        rows = c.execute(
            "SELECT event_id, task, outcome, context, ts, energy FROM episodic_memory "
            "ORDER BY event_id DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(zip(("event_id", "task", "outcome", "context", "ts", "energy"), r))
            for r in rows]


# ================= استخلاص الحقائق الدلالية (9.2) =================

def extract_facts(task, result, event_id=None):
    """
    قواعد بسيطة لاستخلاص الحقائق من مهمة ناجحة:
      «أرسل واتساب لأحمد» ×3 → (أحمد, preferred_channel, whatsapp) بثقة متصاعدة.
      «افتح تطبيق الطقس» ×3  → (المستخدم, uses_app, weather).
      تنفيذ الساعة 17:00     → (المستخدم, active_hour, 17).
    confidence += 0.15 لكل مشاهدة جديدة (تثبت عند >= 0.7 بعد >= 3).
    """
    if not _enabled() or not (result or {}).get("success"):
        return []
    facts = []
    try:
        name, params = learning.abstract_skill(task)
    except Exception:
        name, params = None, None
    if name:
        if name in ("send_whatsapp", "send_sms", "call") and (params or {}).get(
                "recipient") or (params or {}).get("target"):
            who = (params or {}).get("recipient") or (params or {}).get("target")
            channel = {"send_whatsapp": "whatsapp", "send_sms": "sms",
                       "call": "call"}.get(name)
            facts.append((who, "preferred_channel", channel))
        elif name == "open_app" and (params or {}).get("app"):
            facts.append(("المستخدم", "uses_app", params["app"]))
    facts.append(("المستخدم", "active_hour", str(time.localtime().tm_hour)))
    observed = []
    for subject, predicate, obj in facts:
        if observe_fact(subject, predicate, obj, source_event_id=event_id):
            observed.append((subject, predicate, obj))
    return observed


def observe_fact(subject, predicate, obj, source_event_id=None):
    """
    مشاهدة حقيقة: إن وجدت نفس (فاعل/علاقة) زد الثقة والمشاهدات؛
    وإن وجدنا نفس الثلاثة كاملة زد المشاهدات فقط (لا تكرار صفوف).
    يرجع True إن كانت مشاهدة جديدة (لا صف مطابق تماماً).
    """
    init()
    now = time.time()
    with DB_CONN() as c:
        row = c.execute(
            "SELECT fact_id, object, confidence, observations FROM semantic_memory "
            "WHERE subject = ? AND predicate = ? AND object = ?",
            (str(subject), str(predicate), str(obj))).fetchone()
        if row:
            fact_id, _o, conf, obs = row
            conf = min(0.95, conf + 0.15)
            obs += 1
            c.execute(
                "UPDATE semantic_memory SET confidence=?, observations=?, energy=1.0, ts=? "
                "WHERE fact_id=?",
                (round(conf, 3), obs, now, fact_id))
            return False
        # حقيقة منافسة بنفس الفاعل/العلاقة؟ (تغيّر الأداة المفضلة) — استبدلها بعدد مشاهداتها
        old = c.execute(
            "SELECT fact_id, confidence, observations FROM semantic_memory "
            "WHERE subject = ? AND predicate = ?", (str(subject), str(predicate))).fetchone()
        if old and obj in ("whatsapp", "sms", "call"):
            # اجعلها مرشحة للمنافسة بثقة أقل — لا نحذف القديمة فوراً (النسيان يتكفل)
            c.execute(
                "INSERT INTO semantic_memory (subject, predicate, object, confidence, "
                "observations, source_event_id, ts, energy) VALUES (?,?,?,?,1,?,?,1.0)",
                (str(subject), str(predicate), str(obj), 0.45,
                 source_event_id or 0, now))
            return True
        c.execute(
            "INSERT INTO semantic_memory (subject, predicate, object, confidence, "
            "observations, source_event_id, ts, energy) VALUES (?,?,?,?,1,?,?,1.0)",
            (str(subject), str(predicate), str(obj), 0.45,
             source_event_id or 0, now))
    return True


def stable_facts(limit=50):
    """الحقائق المثبتة (confidence >= 0.7 وobservations >= 3) — تستعملها planner"""
    init()
    with DB_CONN() as c:
        rows = c.execute(
            "SELECT subject, predicate, object, confidence, observations "
            "FROM semantic_memory WHERE confidence >= 0.7 AND observations >= 3 "
            "ORDER BY confidence DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(zip(("subject", "predicate", "object", "confidence", "observations"), r))
            for r in rows]


def get_fact(subject, predicate):
    """أعلى حقيقة لفاعل/علاقة (مثل: أحمد + preferred_channel)"""
    init()
    with DB_CONN() as c:
        row = c.execute(
            "SELECT object, confidence, observations FROM semantic_memory "
            "WHERE subject = ? AND predicate = ? ORDER BY confidence DESC LIMIT 1",
            (str(subject), str(predicate))).fetchone()
    if not row:
        return None
    return {"object": row[0], "confidence": row[1], "observations": row[2]}


# ================= الطاقة والنسيان (9.3) =================

def immunized_subjects():
    """
    التحصين: أسماء المستلمين/الأهداف في مهارات متبلورة لا تُمحى ذاكرتها أبداً.
    """
    try:
        names = set()
        for row in _crystallized_parameters():
            for v in row.values():
                if isinstance(v, str) and v:
                    names.add(v)
        return names
    except Exception:
        return set()


def _crystallized_parameters():
    out = []
    try:
        with DB_CONN() as c:
            rows = c.execute(
                "SELECT parameters FROM skills WHERE crystallized = 1").fetchall()
        for (p,) in rows:
            try:
                out.append(json.loads(p or "{}"))
            except Exception:
                pass
    except Exception:
        pass
    return out


def decay(factor=None, period_hours=None, delete_below=None):
    """
    النسيان: اخفض energy بنسبة 10% للسجلات غير المستخدمة خلال 6 ساعات،
    واحذف من نزل تحت 0.2 — عدا المحصّنة (مرتبطة بمهارة متبلورة).
    يُشغَّل كل 6 ساعات (decay_worker). يرجع dict إحصاءات.
    """
    init()
    factor = factor if factor is not None else _cfg("memory", "decay_factor", _DECAY_FACTOR)
    period = period_hours if period_hours is not None else \
        _cfg("memory", "decay_period_hours", _DECAY_PERIOD_HOURS)
    below = delete_below if delete_below is not None else _cfg("memory", "delete_below", _DELETE_BELOW)
    now = time.time()
    older_than = now - float(period) * 3600
    immune = immunized_subjects()
    stats_ = {"decayed_episodic": 0, "decayed_semantic": 0,
              "deleted": 0, "immune": 0}
    with DB_CONN() as c:
        # عرضية: من لم يُستخدم (لا تسجيل استخدام لاحق) خلال الفترة
        rows = c.execute(
            "SELECT event_id, task, energy FROM episodic_memory WHERE ts < ?", (older_than,)).fetchall()
        for event_id, task, energy in rows:
            if _task_immune(task, immune):
                stats_["immune"] += 1
                continue
            new_e = round(float(energy) * (1.0 - float(factor)), 3)
            if new_e < float(below):
                c.execute("DELETE FROM episodic_memory WHERE event_id = ?", (event_id,))
                stats_["deleted"] += 1
            else:
                c.execute("UPDATE episodic_memory SET energy = ? WHERE event_id = ?",
                          (new_e, event_id))
                stats_["decayed_episodic"] += 1
        # دلالية: نفس المنطق على ts (آخر مشاهدة)
        rows = c.execute(
            "SELECT fact_id, subject, energy FROM semantic_memory WHERE ts < ?", (older_than,)).fetchall()
        for fact_id, subject, energy in rows:
            if str(subject) in immune:
                stats_["immune"] += 1
                continue
            new_e = round(float(energy) * (1.0 - float(factor)), 3)
            if new_e < float(below):
                c.execute("DELETE FROM semantic_memory WHERE fact_id = ?", (fact_id,))
                stats_["deleted"] += 1
            else:
                c.execute("UPDATE semantic_memory SET energy = ? WHERE fact_id = ?",
                          (new_e, fact_id))
                stats_["decayed_semantic"] += 1
        # الذاكرة العاملة: امسح المنتهية دائماً
        c.execute("DELETE FROM working_memory WHERE expires_at < ?", (now,))
    return stats_


def _task_immune(task, immune):
    """هل الحلقة مرتبطة بموضوع محصّن (اسم مستلم في مهارة متبلورة)؟"""
    if not immune:
        return False
    t = str(task or "")
    return any(name in t for name in immune)


# ================= «الحلم» في الخلفية (9.4) =================

def battery_status():
    """حالة البطارية عبر termux-battery-status (أفضل جهد — بلا مكتبات)"""
    try:
        out = subprocess.run(["termux-battery-status"], capture_output=True, text=True,
                            timeout=10).stdout
        return json.loads(out)
    except Exception:
        return None


def wifi_connected():
    """هل الواي فاي موصول (termux-wifi-connectioninfo — أفضل جهد)"""
    try:
        out = subprocess.run(["termux-wifi-connectioninfo"], capture_output=True, text=True,
                            timeout=10).stdout
        data = json.loads(out) if out.strip() else {}
        return bool(data.get("ssid"))
    except Exception:
        return False


def screen_off():
    """أفضل جهد للتحقق من الشاشة المغلقة (sysfs) — غير موثوق عبر الأجهزة"""
    for p in ("/sys/class/leds/lcd-backlight/brightness",
              "/sys/class/backlight/panel0-backlight/brightness"):
        try:
            with open(p) as f:
                return int(f.read().strip() or 1) == 0
        except Exception:
            continue
    return False


def dream_conditions():
    """
    شروط الحلم: شاحن + WiFi + شاشة مغلقة + بطارية > 50%.
    require_screen_off=false افتراضياً (كشف الشاشة غير موثوق عبر الأجهزة — قرار موثق).
    """
    bat = battery_status()
    if not bat:
        return False, "تعذر قراءة حالة البطارية (termux-battery-status)"
    pct = int(bat.get("percentage", 0) or 0)
    charging = str(bat.get("status", "")).lower() in ("charging", "full")
    if not charging:
        return False, "الجهاز ليس على الشاحن"
    if pct <= int(_cfg("dream", "battery_min", 50)):
        return False, "البطارية {}% — تحت الحد".format(pct)
    if not wifi_connected():
        return False, "لا WiFi"
    if _cfg("dream", "require_screen_off", False) and not screen_off():
        return False, "الشاشة مفتوحة"
    return True, "شاحن + واي فاي + بطارية {}%".format(pct)


def dream(dry=False):
    """
    مهام الحلم (دمج/تثبيت/اقتراح/حذف) — تُنفَّذ في سلسلة واحدة،
    كل خطوة بلا فشل قاطع (باستثناء يُبتلع ويُستكمل الباقي).
    يرجع تقريراً نصياً بالعمليات.
    """
    init()
    report = []
    with DB_CONN() as c:
        # 1) دمج السجلات المتشابهة: نفس (فاعل/علاقة) بموضوعين → أبقِ الأعلى ثقة
        rows = c.execute(
            "SELECT subject, predicate, object, fact_id, confidence, observations "
            "FROM semantic_memory ORDER BY confidence DESC").fetchall()
        seen = {}
        for subject, predicate, obj, fact_id, conf, obs in rows:
            k = (str(subject), str(predicate))
            if k in seen:
                main_id, main_conf, main_obs = seen[k]
                c.execute("UPDATE semantic_memory SET confidence=?, observations=?, "
                          "energy=1.0 WHERE fact_id=?",
                          (round(min(0.95, main_conf + 0.10), 3), main_obs + obs, main_id))
                c.execute("DELETE FROM semantic_memory WHERE fact_id=?", (fact_id,))
                report.append("دمج: {} {} → {} (ثقة صاعدة)".format(subject, predicate, obj))
            else:
                seen[k] = (fact_id, conf, obs)
        # 2) رفع ثقة الحقائق المتكررة (observations عالية وثقة دون العتبة)
        rows = c.execute(
            "SELECT fact_id, observations FROM semantic_memory "
            "WHERE observations >= 3 AND confidence < 0.7").fetchall()
        for fact_id, obs in rows:
            c.execute("UPDATE semantic_memory SET confidence=? WHERE fact_id=?",
                      (round(min(0.7, 0.30 + 0.10 * int(obs)), 3), fact_id))
        # 3) حذف السجلات منخفضة الطاقة (غير المحصّنة)
        immune = immunized_subjects()
        rows = c.execute(
            "SELECT fact_id, subject FROM semantic_memory WHERE energy < 0.2").fetchall()
        for fact_id, subject in rows:
            if str(subject) in immune:
                continue
            c.execute("DELETE FROM semantic_memory WHERE fact_id=?", (fact_id,))
            report.append("حذف حقيقة منخفضة الطاقة")
    # 4) اقتراح مهارات جديدة من أنماط متكررة في العرضية
    for s in suggest_skills_from_patterns():
        report.append("اقتراح مهارة جديدة: " + s)
    return report or ["لا شيء يُدمج/يُحذف الآن"]


def suggest_skills_from_patterns(min_repeat=3):
    """
    من episodic_memory: تجميع الأوامر الناجحة بالنية+ساعة النهار —
    تكرار >= 3 في نافذة ساعتين متجاورتين → نمط مرشح لمهارة/اقتراح استباقي.
    (يستعمله dream_worker وpattern_detector الموسع.)
    """
    init()
    try:
        with DB_CONN() as c:
            rows = c.execute(
                "SELECT task, ts FROM episodic_memory WHERE outcome = 1 "
                "ORDER BY ts DESC LIMIT 400").fetchall()
    except Exception:
        return []
    buckets = {}
    for task, ts in rows:
        try:
            name, _params = learning.abstract_skill(task)
        except Exception:
            continue
        if not name:
            continue
        hour = time.localtime(float(ts or 0)).tm_hour
        buckets.setdefault((name, hour), []).append(task)
    out = []
    for (name, hour), tasks in buckets.items():
        if len(tasks) >= int(min_repeat):
            out.append("{} تتكرر {} مرات حوالي الساعة {}:00 — مرشحة لنمط/مهارة".format(
                name, len(tasks), hour))
    return out


def memory_stats():
    """إحصاءات الذاكرة للعرض في --stats"""
    init()
    with DB_CONN() as c:
        wm = c.execute("SELECT COUNT(*) FROM working_memory").fetchone()[0]
        ep = c.execute("SELECT COUNT(*) FROM episodic_memory").fetchone()[0]
        sem = c.execute("SELECT COUNT(*) FROM semantic_memory").fetchone()[0]
        stable = c.execute(
            "SELECT COUNT(*) FROM semantic_memory WHERE confidence >= 0.7 "
            "AND observations >= 3").fetchone()[0]
    return {"working": wm, "episodic": ep, "semantic": sem, "stable_facts": stable}


def prefer_channel(task):
    """
    9.2 — تفضيل الأداة من الحقائق الدلالية (تستدعى قبل التخطيط):
    «أرسل رسالة لـ أحمد: مرحبا» مع حقيقة (أحمد يفضل واتساب) →
    «أرسل واتساب لأحمد: مرحبا». يرجع الأمر (كما هو إن لا حقيقة/لا رسالة).
    """
    try:
        import deep_links
        parsed = deep_links.parse(task)
    except Exception:
        return task
    if not parsed or parsed.get("kind") != "sms":
        return task
    args = parsed.get("args", {})
    who = args.get("recipient", "")
    if not who:
        return task
    fact = get_fact(who, "preferred_channel")
    if fact and fact.get("object") == "whatsapp" and fact.get("confidence", 0) >= 0.7:
        msg = args.get("message", "")
        converted = "أرسل واتساب لـ {}: {}".format(who, msg) if msg else \
            "أرسل واتساب لـ {}".format(who)
        return converted
    return task
