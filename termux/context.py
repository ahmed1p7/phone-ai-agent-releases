# -*- coding: utf-8 -*-
"""
سياق إيكو وتعلمه (M7B):
- آخر الأوامر الخمسة (نصها، نتيجتها، وقتها) في مجلد البيانات — يعيش قليلاً
  ويمسح متى شئت. يغذي الطبقات العليا بسطر واحد من التاريخ عند الحاجة.
- أسماء المستخدم البديلة (user_aliases في config): «أمي» → رقم/اسم جهة
  الاتصال — تُستبدل في نص الأمر قبل أي فهم حتى تصله المعطيات كاملة.
- نسب نجاح التطبيقات (app_stats): كم أمراً نجح داخل كل تطبيق — تعرض في
  --apps-status وتساعد التشخيص.
كل الدوال نقية أو ملفية فقط — قابلة للاختبار بلا هاتف.
"""
import json
import os
import re
import time

import paths
from matcher.normalize import normalize

RECENT_PATH = os.path.join(paths.DATA_DIR, "context.json")
APP_STATS_PATH = os.path.join(paths.DATA_DIR, "app_stats.json")
MAX_RECENT = 5


# ================= آخر الأوامر =================

def _load(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _save(path, data):
    try:
        os.makedirs(paths.DATA_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def record_command(text, summary="", success=None):
    """تسجيل أمر جديد في السياق (آخر ٥ فقط)"""
    items = _load(RECENT_PATH, [])
    items.append({"text": text, "summary": summary or "",
                  "success": success, "ts": time.time()})
    _save(RECENT_PATH, items[-MAX_RECENT:])
    return items[-MAX_RECENT:]


def finish_command(text, summary="", success=None):
    """M7B — تحديث آخر دخول لهذا الأمر بنتيجته (بعد انتهاء المهمة)"""
    items = _load(RECENT_PATH, [])
    for item in reversed(items):
        if item.get("text") == text:
            item["summary"] = summary or ""
            item["success"] = success
            break
    _save(RECENT_PATH, items[-MAX_RECENT:])
    return items[-MAX_RECENT:]


def recent(n=MAX_RECENT):
    """آخر الأوامر (الأقدم أولاً)"""
    items = _load(RECENT_PATH, [])
    return items[-n:]


def clear():
    _save(RECENT_PATH, [])


# ================= أسماء المستخدم البديلة =================

def resolve_aliases(text, aliases):
    """
    استبدال الأسماء البديلة بمعانيها في نص الأمر (دالة نقية):
    «أرسل رسالة لأمي» + {«أمي»: «0501234567»} → «أرسل رسالة ل0501234567».
    الاستبدال على كلمات كاملة (بعد التطبيع) — ويدعم اتصال حروف الجر
    (لـ/بـ/والـ) بالاسم مثل «لأمي» فتُحفظ اللام وتلحق بالقيمة.
    """
    if not text or not aliases:
        return text
    out = text
    for alias, value in aliases.items():
        na = normalize(str(alias))
        if not na or not value:
            continue
        for w in text.split():
            nw = normalize(w)
            prefix = ""
            if nw == na:
                pass
            else:
                for p in ("وال", "بال", "ل", "ب", "و", "ك", "ف"):
                    if nw.startswith(p) and normalize(w[len(p):]) == na:
                        prefix = p
                        break
                else:
                    continue
            replacement = (prefix + str(value)) if prefix else str(value)
            out = re.sub(r"(?<!\S)" + re.escape(w) + r"(?!\S)", replacement, out)
    return out


# ================= نسب نجاح التطبيقات =================

def record_app_run(package, ok):
    """تسجيل تشغيل أمر داخل تطبيق (نجاح/فشل) — لعرض نسب النجاح لكل تطبيق"""
    if not package:
        return
    stats = _load(APP_STATS_PATH, {})
    entry = stats.get(package) or {"runs": 0, "ok": 0}
    entry["runs"] += 1
    if ok:
        entry["ok"] += 1
    stats[package] = entry
    _save(APP_STATS_PATH, stats)


def app_success_rate(package):
    """نسبة نجاح الأوامر داخل تطبيق — دالة نقية على القاموس"""
    entry = (_load(APP_STATS_PATH, {}) or {}).get(package) or {}
    runs = int(entry.get("runs", 0))
    if runs <= 0:
        return None
    return int(entry.get("ok", 0)) / float(runs)


def app_stats():
    """كل إحصاءات التطبيقات (لعرضها في --apps-status)"""
    return _load(APP_STATS_PATH, {})
