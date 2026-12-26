# -*- coding: utf-8 -*-
"""
المطابقة التقريبية Fuzzy (الخطوة 4) على task_name و keywords.
تجمع بين:
- نسبة تشابه الحروف (SequenceMatcher)
- نسبة تطابق الكلمات (Jaccard على مجموعات الكلمات)
وتأخذ الأعلى — لأن أمراً مثل «شغل الانستغرام» يجب أن يطابق «افتح إنستغرام»
مع أن الحروف تختلف جزئياً.
"""
import difflib

from matcher.normalize import normalize


def similarity(a, b):
    """درجة التشابه بين نصين (0.0 إلى 1.0) بعد التطبيع العربي"""
    na, nb = normalize(a), normalize(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    # ١) تشابه الحروف
    char_ratio = difflib.SequenceMatcher(None, na, nb).ratio()
    # ٢) تشابه الكلمات (ترتيب الكلمات لا يهم)
    ta, tb = set(na.split()), set(nb.split())
    token_ratio = len(ta & tb) / len(ta | tb) if (ta or tb) else 0.0
    return max(char_ratio, token_ratio)


def find_best(query, items, key=None):
    """
    البحث عن أفضل مطابقة من قائمة عناصر.
    items: قائمة نصوص أو قائمة كائنات (استخدم key لاستخراج النص منها).
    يرجع (أفضل عنصر أو None، درجة التشابه).
    """
    if not items:
        return None, 0.0

    def text_of(item):
        return item if key is None else key(item)

    best, best_score = None, 0.0
    for item in items:
        score = similarity(query, text_of(item))
        if score > best_score:
            best_score = score
            best = item
    return best, best_score
