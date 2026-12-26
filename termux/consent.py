# -*- coding: utf-8 -*-
"""
v2 القسم 13.1 — الموافقة الصريحة (Consent):
- جدول consents: (consent_id, tool_name, scope, granted, granted_at, expires_at).
- الأدوات/الأوامر الحساسة تطلب موافقة المرة الأولى لكل نطاق (مثل call:أحمد).
- 3 موافقات على نفس النطاق → «تصريح دائم» (expires_at = NULL).
- قائمة الأدوات الحساسة من config: consent.require_for (قابلة للتعديل).
- كل قرار يُسجل في سجل التدقيق (audit.py) — من وافق ومتى وعلى ماذا.
"""
import time

import learning

DB_CONN = learning._conn

# الأدوات الحساسة افتراضياً (تُقارأ من config: consent.require_for)
DEFAULT_REQUIRE_FOR = [
    "call", "sms", "whatsapp", "share_text", "reply_notification",
    "write_file", "delete_file", "toggle_wifi", "toggle_bluetooth",
    "set_alarm", "set_timer",
]

_APPROVALS_FOR_PERMANENT = 3


def _cfg():
    try:
        import security
        return security.CONFIG.get("consent") or {}
    except Exception:
        return {}


def enabled():
    """consent.enabled=false يعطّل كل البوابات (قيد 6: قابل للتعطيل)"""
    return bool(_cfg().get("enabled", True))


def init():
    with DB_CONN() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS consents (
                consent_id INTEGER PRIMARY KEY AUTOINCREMENT,
                tool_name TEXT DEFAULT '',
                scope TEXT DEFAULT '',
                granted INTEGER DEFAULT 0,
                granted_at REAL DEFAULT 0,
                expires_at REAL DEFAULT 0
            )"""
        )
        c.execute(
            "CREATE INDEX IF NOT EXISTS idx_consents_scope ON consents(tool_name, scope)")


def scope_for(task):
    """اشتقاق نطاق من أمر: «اتصل على أحمد» → call:أحمد (دالة نقية)."""
    try:
        import deep_links
        parsed = deep_links.parse(task)
        if parsed:
            kind = parsed["kind"]
            args = parsed.get("args", {})
            who = args.get("recipient") or args.get("target") or ""
            if who:
                return "{}:{}".format(kind, who)
            return kind
    except Exception:
        pass
    try:
        from matcher.normalize import normalize
        return "command:" + normalize(task)[:80]
    except Exception:
        return "command:" + str(task)[:80]


def _find(tool_name, scope):
    """أعلى موافقة سارية (دائمة أو غير منتهية) للنطاق."""
    init()
    now = time.time()
    with DB_CONN() as c:
        rows = c.execute(
            "SELECT granted, expires_at FROM consents "
            "WHERE tool_name = ? AND scope = ? ORDER BY consent_id DESC",
            (str(tool_name), str(scope))).fetchall()
    for granted, expires_at in rows:
        if not granted:
            continue
        if expires_at in (0, None) or float(expires_at) > now:
            return True
    return False


def record_decision(tool_name, scope, granted, ttl_hours=None):
    """تسجيل قرار موافقة/رفض. ttl_hours=None → دائم."""
    init()
    expires = 0 if ttl_hours is None else time.time() + float(ttl_hours) * 3600
    with DB_CONN() as c:
        c.execute(
            "INSERT INTO consents (tool_name, scope, granted, granted_at, expires_at) "
            "VALUES (?,?,?,?,?)",
            (str(tool_name), str(scope), 1 if granted else 0, time.time(), expires))
    try:
        import audit
        audit.log("consent:" + str(tool_name),
                  {"scope": str(scope), "granted": bool(granted),
                   "permanent": ttl_hours is None},
                  granted, "نطاق {}".format(scope))
    except Exception:
        pass


def _approvals_count(tool_name, scope):
    init()
    with DB_CONN() as c:
        return c.execute(
            "SELECT COUNT(*) FROM consents WHERE tool_name = ? AND scope = ? AND granted = 1",
            (str(tool_name), str(scope))).fetchone()[0]


def is_sensitive(tool_name):
    return str(tool_name) in [str(x) for x in
                              (_cfg().get("require_for") or DEFAULT_REQUIRE_FOR)]


def check(tool_name, scope="", confirm_fn=None, prompt_extra=""):
    """
    البوابة: هل النطاق مسموح؟ إن لا → اسأل المستخدم مرة واحدة صوتياً/كتابياً
    («تسمح لي أتصل بأحمد؟») وسجّل القرار. 3 موافقات → تصريح دائم.
    يرجع True (مسموح) / False (رفض أو غير حساس معطّل... الأدوات غير الحساسة True دوماً).
    """
    if not enabled():
        return True
    if not is_sensitive(tool_name):
        return True
    scope = str(scope or tool_name)
    if _find(tool_name, scope):
        return True
    question = "تسمح لي {}؟ (النطاق: {})".format(
        prompt_extra or tool_name, scope)
    ok = False
    if confirm_fn is not None:
        try:
            ok = bool(confirm_fn(question))
        except Exception:
            ok = False
    else:
        try:
            import security
            ok = bool(security.confirm(question))
        except Exception:
            ok = False
    if not ok:
        record_decision(tool_name, scope, False)
        return False
    # الموافقة مؤقتة لمرة واحدة (هذه المهمة فقط): الموافقة الثالثة على نفس
    # النطاق تصنع تصريحاً دائماً (expires_at = NULL) فلا يُسأل المستخدم مجدداً.
    n = _approvals_count(tool_name, scope)
    permanent = (n + 1) >= _APPROVALS_FOR_PERMANENT
    _record_grant(tool_name, scope, permanent)
    if permanent:
        print("تصريح دائم: {} لن يُسأل عن النطاق {} مجدداً".format(tool_name, scope))
    return True


def _record_grant(tool_name, scope, permanent):
    init()
    now = time.time()
    # دائم: expires_at = 0 — ومرة واحدة غير دائمة: صالحة ثانيتين لهذه المهمة
    expires = 0 if permanent else now + 2.0
    with DB_CONN() as c:
        c.execute(
            "INSERT INTO consents (tool_name, scope, granted, granted_at, expires_at) "
            "VALUES (?,?,?,?,?)",
            (str(tool_name), str(scope), 1, now, expires))
    try:
        import audit
        audit.log("consent:" + str(tool_name),
                  {"scope": str(scope), "granted": True, "permanent": permanent},
                  True, "نطاق {}".format(scope))
    except Exception:
        pass


def consents_list():
    """عرض القرارات: يرجع قائمة قواميس (للأمر --consents والفحص)"""
    init()
    with DB_CONN() as c:
        rows = c.execute(
            "SELECT consent_id, tool_name, scope, granted, granted_at, expires_at "
            "FROM consents ORDER BY consent_id DESC LIMIT 100").fetchall()
    return [dict(zip(("consent_id", "tool_name", "scope", "granted",
                      "granted_at", "expires_at"), r)) for r in rows]


def stats():
    init()
    with DB_CONN() as c:
        total = c.execute("SELECT COUNT(*) FROM consents").fetchone()[0]
        granted = c.execute("SELECT COUNT(*) FROM consents WHERE granted=1").fetchone()[0]
        permanent = c.execute(
            "SELECT COUNT(*) FROM consents WHERE granted=1 AND expires_at=0").fetchone()[0]
    return {"total": total, "granted": granted, "permanent": permanent}
