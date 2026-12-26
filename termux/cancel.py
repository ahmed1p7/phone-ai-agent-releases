# -*- coding: utf-8 -*-
"""
M7A — إلغاء الأمر الجاري:
- ملف إشارة في مجلد البيانات تُفحص كل خطوة تنفيذ (بلا استطلاع شبكي).
- طرق الإلغاء: python eiko.py --cancel، أو قول «ألغِ الأمر» عند الوكيل الدائم
  (POST /command → يلمس الملف)، أو Ctrl-C في الوضع النصي.
- كل الحلقات التنفيذية تفحصه بين الخطوات وتتوقف نظيفة عند أول إشارة.
"""
import os

import paths
from matcher.normalize import normalize

CANCEL_FILE = os.path.join(paths.DATA_DIR, ".eiko_cancel")

# عبارات إلغاء الأمر (تُطابق بعد التطبيع)
CANCEL_WORDS = (
    "الغ الامر", "الغي الامر", "ايقاف الامر", "وقف الامر",
    "cancel", "stop the task", "abort",
)


def touch():
    """إنشاء إشارة الإلغاء — تُرى عند أقرب خطوة تنفيذ"""
    try:
        os.makedirs(paths.DATA_DIR, exist_ok=True)
        with open(CANCEL_FILE, "w", encoding="utf-8") as f:
            f.write("cancel")
    except Exception:
        pass


def requested():
    """هل هناك طلب إلغاء معلق؟"""
    try:
        return os.path.exists(CANCEL_FILE)
    except Exception:
        return False


def clear():
    """إزالة إشارة الإلغاء (بعد تنفيذها أو عند بدء مهمة جديدة)"""
    try:
        os.remove(CANCEL_FILE)
    except OSError:
        pass


def is_cancel_text(text):
    """هل هذا النص أمر إلغاء؟ («ألغِ الأمر» / «إيقاف الأمر» / cancel)"""
    if not text:
        return False
    n = normalize(text)
    return any(w in n for w in CANCEL_WORDS)
