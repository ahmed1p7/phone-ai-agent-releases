# -*- coding: utf-8 -*-
"""
حزمة المطابقة الذكية (الخطوة 4):
- normalize: تطبيع النص العربي (تشكيل، أ/إ/آ، ة/ه، ى/ي).
- fuzzy: مطابقة تقريبية على task_name و keywords.
- embeddings: تمثيلات دلالية عربية (اختياري — إن لم تُثبَّت يعمل إيكو بالطبقتين الأوليين).
"""
from matcher.normalize import normalize, keywords
from matcher.fuzzy import similarity, find_best

__all__ = ["normalize", "keywords", "similarity", "find_best"]
