# -*- coding: utf-8 -*-
"""
سجل التطبيقات (M4) — apps.db (SQLite في مجلد البيانات):
- لكل تطبيق: الحزمة، الاسم، التصنيف، رقم الإصدار، أول ظهور وآخر استخدام،
  والقدرات (JSON من شجرة العناصر).
- يُبنى من GET /apps ويُحدَّث كل 24 ساعة أو عند تغيّر رقم إصدار التطبيق.
- تصنيف تلقائي: رسائل/اتصالات/وسائط/تواصل/تسوق/أدوات/إعدادات — والبنوك
  والمحافظ = فئة محروسة (banking) تُطلب في التأكيد الصوتي.
- تغيّر إصدار التطبيق → مساراته في trajectory_db تُعلَّم «يحتاج مراجعة» —
  لا تُحذف أبداً.
- أسماء بديلة ثنائية اللغة (config: apps_aliases) + مطابقة fuzzy وكشف الغموض
  («أيهما تقصد؟» عند تطابق تطبيقين).
"""
import json
import os
import re
import sqlite3
import time

import paths

DB_PATH = os.path.join(paths.DATA_DIR, "apps.db")

REFRESH_TTL_HOURS = 24

# ---------------- التصنيف التلقائي (M4) ----------------

# أنماط على الحزمة أو الاسم — بالترتيب: أول فائز يأخذ التطبيق
_CATEGORY_RULES = [
    ("banking",    ["bank", "alahli", "rajhi", "emiratesnbd", "sabb", "wallet",
                    "stcpay", "urpay", "tamara", "tabby", "geidea", "fawry",
                    "sadad", "mada"],
                  ["بنك", "مصرف", "محفظة", "الدفع", "راجحي", "الأهلي"]),
    ("messaging",  ["whatsapp", "telegram", "messenger", "sms", "mms",
                    "viber", "signal", "imessage"],
                  ["واتساب", "برقية", "تيليجرام", "ماسنجر", "رسائل"]),
    ("calls",       ["dialer", "phone", "contacts", "callerid", "sim"],
                  ["الهاتف", "الهاتف", "اتصال", "جهات الاتصال", "المكالمات"]),
    ("social",     ["instagram", "facebook", "twitter", "snapchat",
                    "linkedin", "threads"],
                  ["انستغرام", "فيسبوك", "تويتر", "سناب"]),
    ("media",      ["youtube", "music", "player", "camera", "gallery",
                    "photos", "netflix", "spotify", "tiktok", "vlc"],
                  ["يوتيوب", "موسيقى", "كاميرا", "معرض", "الصور", "فيديو"]),
    ("shopping",   ["amazon", "shein", "aliexpress", "noon", "namshi",
                    "opensooq", "haraj"],
                  ["امازون", "شوين", "نون", "حراج"]),
    ("tools",      ["calculator", "clock", "calendar", "file", "notes",
                    "recorder", "compass", "flashlight", "weather"],
                  ["حاسبة", "ساعة", "تقويم", "الملفات", "ملاحظات", "تسجيل"]),
    ("settings",   ["settings", "configuration"],
                  ["الإعدادات", "الاعدادات", "الضبط"]),
]

# الفئات المحروسة (تأكيد إلزامي + لا لقطات ولا كتابة داخلها)
PROTECTED_CATEGORIES = ("banking",)


def categorize(package, label):
    """تصنيف تطبيق من حزمته واسمه — دالة نقية (تُختبر بلا هاتف)"""
    pkg = (package or "").lower()
    lab = (label or "")
    lab_norm = lab.lower()
    for category, pkg_patterns, ar_patterns in _CATEGORY_RULES:
        for p in pkg_patterns:
            if p and p in pkg:
                return category
        for a in ar_patterns:
            if a in lab or a in lab_norm:
                return category
    return "other"


def is_protected_category(category):
    return category in PROTECTED_CATEGORIES


# ---------------- قاعدة البيانات ----------------

def _conn():
    paths.ensure_dirs()
    return sqlite3.connect(DB_PATH)


def init():
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS apps (
                package TEXT PRIMARY KEY,
                label TEXT DEFAULT '',
                category TEXT DEFAULT 'other',
                version_code INTEGER DEFAULT 0,
                first_seen REAL DEFAULT 0,
                last_seen REAL DEFAULT 0,
                last_refresh REAL DEFAULT 0,
                capabilities TEXT DEFAULT '{}'
            )"""
        )


def _config():
    try:
        from security import CONFIG
        return CONFIG
    except Exception:
        return {}


def refresh(apps_list=None, force=False, ttl_hours=REFRESH_TTL_HOURS):
    """
    تحديث السجل من قائمة التطبيقات (GET /apps) — كل ttl_hours أو بالمطلوب.
    تغيّر رقم الإصدار → مسارات التطبيق تُعلَّم «يحتاج مراجعة» في trajectory_db.
    يرجع إحصاءات {total, updated, version_changed}.
    """
    if apps_list is None:
        try:
            import phone
            res = phone.apps()
            apps_list = res.get("apps", []) if res.get("ok") else []
        except Exception:
            apps_list = []
    init()
    now = time.time()
    stats = {"total": 0, "updated": 0, "version_changed": 0}
    with _conn() as c:
        existing = dict(
            (r[0], {"version_code": r[1], "last_refresh": r[2]})
            for r in c.execute(
                "SELECT package, version_code, last_refresh FROM apps").fetchall()
        )
        for app in apps_list or []:
            pkg = (app.get("package") or "").strip()
            if not pkg:
                continue
            label = app.get("app", "")
            vc = int(app.get("vc", app.get("version_code", 0)) or 0)
            stats["total"] += 1
            row = existing.get(pkg)
            if row is not None:
                if not force and now - (row.get("last_refresh") or 0) < ttl_hours * 3600:
                    if row.get("version_code") != vc and vc > 0:
                        # تحديث إصدار رغم حداثة السجل — يخطف المراجعة
                        pass
                    else:
                        continue
            category = categorize(pkg, label)
            if row is None:
                c.execute(
                    "INSERT INTO apps(package, label, category, version_code, first_seen, "
                    "last_seen, last_refresh) VALUES (?,?,?,?,?,?,?)",
                    (pkg, label, category, vc, now, now, now),
                )
                stats["updated"] += 1
            else:
                changed = vc > 0 and row.get("version_code") != vc
                c.execute(
                    "UPDATE apps SET label=?, category=?, version_code=?, last_refresh=? "
                    "WHERE package=?",
                    (label, category, vc or row.get("version_code", 0), now, pkg),
                )
                stats["updated"] += 1
                if changed:
                    stats["version_changed"] += 1
                    try:
                        mark_needs_review(pkg)
                        print("سجل التطبيقات: تحدّث {} — مساراته تحتاج مراجعة (لم تُحذف)".format(pkg))
                    except Exception:
                        pass
    return stats


def enrich(apps_list):
    """
    إثراء قائمة التطبيقات بالأسماء البديلة من config (apps_aliases):
    يرجع قائمة جديدة = الأصلية + إدخالات {app: الاسم البديل, package: الحزمة}
    لكل اسم بديل (تكرار الحزمة مقصود: المطابقة تتم على الأسماء أيضاً).
    """
    aliases = _config().get("apps_aliases", {}) or {}
    out = list(apps_list or [])
    known = set((a.get("app"), a.get("package")) for a in out)
    for alias, pkg in aliases.items():
        if pkg and (alias, pkg) not in known:
            out.append({"app": alias, "package": pkg})
    return out


def _aliases_reverse():
    """حزمة → أسمائها البديلة (للمطابقة)"""
    out = {}
    for alias, pkg in (_config().get("apps_aliases", {}) or {}).items():
        out.setdefault(pkg, []).append(alias)
    return out


def resolve(value, apps_list=None):
    """
    M4 — مطابقة اسم تطبيق (عربي/إنجليزي/بديل) مع كشف الغموض:
    يرجع:
      (الحزمة, أعلى_تشابه)                    — تطابق واضح
      (None, [المرشحون])                       — غموض: تطابقان متقاربان
      (None, [])                                — لا شيء فوق العتبة
    """
    if not value:
        return None, []
    if apps_list is None:
        apps_list = apps()
    from matcher import normalize
    from matcher.fuzzy import similarity
    nvalue = normalize(value)
    rev = _aliases_reverse()
    scored = []
    for app in apps_list or []:
        pkg = app.get("package", "")
        label = app.get("app", "")
        alias_best = max((similarity(nvalue, normalize(a)) for a in rev.get(pkg, [])),
                         default=0.0)
        score = max(
            similarity(value, label),
            similarity(nvalue, normalize(label)),
            similarity(nvalue, pkg),
            alias_best,
        )
        scored.append((score, pkg, label))
    if not scored:
        return None, []
    scored.sort(reverse=True)
    best_score, best_pkg, best_label = scored[0]
    if best_score < 0.45:
        return None, []
    # غموض: مرشح آخر قريب جداً من الأفضل (فرق ≤ 0.15 وفوق العتبة)
    if len(scored) > 1:
        second = scored[1]
        if second[0] >= 0.45 and best_score - second[0] <= 0.15:
            candidates = [
                {"package": p, "app": l, "score": s} for s, p, l in scored[:2]
            ]
            return None, candidates
    return best_pkg, best_score


def apps():
    """قائمة التطبيقات من السجل (أو من الهاتف عند سجل فارغ)"""
    init()
    with _conn() as c:
        rows = c.execute(
            "SELECT label, package FROM apps ORDER BY last_seen DESC").fetchall()
    if rows:
        return [{"app": r[0], "package": r[1]} for r in rows]
    try:
        import phone
        res = phone.apps()
        if res.get("ok"):
            return res.get("apps", [])
    except Exception:
        pass
    return []


def update_last_used(package):
    """تسجيل آخر استخدام لتطبيق (يستعمله ترتيب المطابقة)"""
    if not package:
        return
    init()
    with _conn() as c:
        c.execute("UPDATE apps SET last_seen=? WHERE package=?", (time.time(), package))


# ---------------- قدرات التطبيق (من شجرة العناصر) ----------------

def analyze_capabilities(screen):
    """
    M4 — استخراج قدرات واجهة من شجرة عناصر الشاشة الحالية — دالة نقية.
    يبحث عن: حقل بحث، حقول إدخال، قوائم، أزرار إرسال، WebView/Canvas.
    """
    caps = {
        "search_field": False,
        "input_fields": 0,
        "lists": 0,
        "send_buttons": 0,
        "webview": False,
        "canvas": False,
    }
    for node in (screen or {}).get("ui_tree", []) or (screen or {}).get("nodes", []):
        cls = str(node.get("cls", "")).lower()
        text = str(node.get("text", "")).lower()
        desc = str(node.get("desc", "")).lower()
        res = str(node.get("res", "")).lower()
        blob = " ".join((cls, text, desc, res))
        if node.get("editable"):
            caps["input_fields"] += 1
            if re.search(r"search|query|بحث|ابحث", blob):
                caps["search_field"] = True
        if re.search(r"list|recycler|grid", cls):
            caps["lists"] += 1
        if re.search(r"^(إرسال|ارسال|أرسل|ارسل|send|submit)$", text.strip()) and node.get("clickable"):
            caps["send_buttons"] += 1
        if "webview" in cls:
            caps["webview"] = True
        if re.search(r"canvas|texture|surface", cls):
            caps["canvas"] = True
    return caps


def record_capabilities(package, screen):
    """تخزين قدرات التطبيق من شجرته (فقط إن تغيّرت)"""
    if not package or not (screen or {}).get("ok"):
        return
    caps = analyze_capabilities(screen)
    init()
    with _conn() as c:
        row = c.execute("SELECT capabilities FROM apps WHERE package=?", (package,)).fetchone()
        old = json.loads(row[0]) if row and row[0] else {}
        if old != caps:
            c.execute("UPDATE apps SET capabilities=? WHERE package=?",
                      (json.dumps(caps, ensure_ascii=False), package))


def get_capabilities(package):
    init()
    with _conn() as c:
        row = c.execute("SELECT capabilities FROM apps WHERE package=?", (package,)).fetchone()
    return json.loads(row[0]) if row and row[0] else {}


# ---------------- مسارات تحتاج مراجعة عند تحديث التطبيق ----------------

def mark_needs_review(package):
    """تعليم مسارات التطبيق في trajectory_db «تحتاج مراجعة» (لا حذف)"""
    from training import trajectory_db
    trajectory_db.mark_needs_review(package)


def summary():
    """ملخص السجل لعرضه بـ --apps-status"""
    init()
    with _conn() as c:
        rows = c.execute(
            "SELECT category, COUNT(*) FROM apps GROUP BY category ORDER BY COUNT(*) DESC"
        ).fetchall()
        total = c.execute("SELECT COUNT(*) FROM apps").fetchone()[0]
    protected = list_protected()
    cats = {r[0]: r[1] for r in rows}
    return {"total": total, "categories": cats, "protected": protected}


def list_protected():
    """الحزم المحروسة: فئتها banking + قائمة protected_apps اليدوية"""
    init()
    out = []
    with _conn() as c:
        placeholders = ",".join("?" for _ in PROTECTED_CATEGORIES)
        try:
            rows = c.execute(
                "SELECT package FROM apps WHERE category IN ({})".format(placeholders),
                tuple(PROTECTED_CATEGORIES)).fetchall()
            out.extend(r[0] for r in rows)
        except sqlite3.OperationalError:
            pass
    out.extend(p for p in _config().get("protected_apps", []) if p not in out)
    return out
