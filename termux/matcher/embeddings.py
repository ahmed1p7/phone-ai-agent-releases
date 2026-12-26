# -*- coding: utf-8 -*-
"""
Embeddings عربية (الخطوة 4 — اختيارية تماماً):
النموذج: paraphrase-multilingual-MiniLM-L12-v2
التثبيت الثقيل (مئات الميغابايت ويحتاج إنترنت أول مرة):
    pip install sentence-transformers
النماذج تُخزَّن في /sdcard/Eiko/models — كل البيانات داخل مجلد إيكو فقط.

إن لم تكن المكتبة مثبتة أو النموذج متاحاً: ترجع available() = False
ويعمل إيكو كاملاً بالتطبيع + المطابقة التقريبية فقط — لا خطأ ولا توقف.
"""
import os

_MODEL = None
_LOAD_ERROR = None

try:
    import sentence_transformers as _st

    def _model():
        """تحميل النموذج مرة واحدة (Lazy) — يحفظه في مجلد بيانات إيكو"""
        global _MODEL, _LOAD_ERROR
        if _MODEL is not None:
            return _MODEL
        if _LOAD_ERROR is not None:
            return None
        try:
            from paths import MODELS_DIR
            os.environ.setdefault("SENTENCE_TRANSFORMERS_HOME", MODELS_DIR)
            os.environ.setdefault("HF_HOME", MODELS_DIR)
            os.environ.setdefault("TRANSFORMERS_CACHE", os.path.join(MODELS_DIR, "cache"))
            _MODEL = _st.SentenceTransformer("paraphrase-multilingual-MiniLM-L12-v2")
        except Exception as e:  # لا إنترنت أو مشكلة تحميل — ليس خطأ فادحاً
            _LOAD_ERROR = str(e)
            return None
        return _MODEL

    def available():
        """هل الـ embeddings متاحة الآن؟"""
        return _model() is not None

    def embed(texts):
        """تمثيل قائمة نصوص كمتجهات — أو None إن لم يتوفر النموذج"""
        m = _model()
        if m is None:
            return None
        try:
            return m.encode(list(texts), normalize_embeddings=True)
        except Exception:
            return None

    def similarity(query, candidates):
        """
        درجات تشابه دلالية بين query وكل candidate.
        يرجع قائمة درجات بنفس ترتيب candidates — أو None إن لم يتوفر النموذج.
        """
        import numpy as _np  # يأتي مع sentence-transformers
        m = _model()
        if m is None:
            return None
        vecs = embed([query] + list(candidates))
        if vecs is None:
            return None
        q = _np.asarray(vecs[0])
        cs = _np.asarray(vecs[1:])
        return list((cs @ q).tolist())

except ImportError:
    # sentence-transformers غير مثبتة — إيكو يعمل بدونها كاملاً

    def available():
        return False

    def embed(texts):
        return None

    def similarity(query, candidates):
        return None
