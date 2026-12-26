# -*- coding: utf-8 -*-
"""
v2 القسم 12.1 — توجيه النماذج (router):
  المستوى 0 (بلا نموذج): مهارة متبلورة أو أداة مباشرة — زمن < 50ms.
  المستوى 1 (قواعد + regex): أمر بسيط معروف — زمن < 100ms.
  المستوى 2 (نموذج محلي 1.5B/2B): أوامر مركبة غير معروفة — 1-2s.
  المستوى 3 (سحابي اختياري، مطفأ افتراضياً): الأوامر المعقدة جداً.
العتبات من config: routing.thresholds (قابلة للضبط) — وكل قرار يُعرض
(--layers) ويُسجَّل سببه في التقرير.
"""
import json


def _cfg():
    try:
        import security
        return security.CONFIG.get("routing") or {}
    except Exception:
        return {}


def _thresholds():
    return _cfg().get("thresholds") or {}


def decide(command, local_text_ok=None):
    """
    قرار التوجيه لأمر: يرجع {"level": 0..3, "reason": "..."}.
    local_text_ok: جاهزية النموذج المحلي (يفحصها إن لم تُمرَّر).
    """
    reason = ""

    # ============ المستوى 0 — بلا نموذج ============
    try:
        import learning
        name, _params = learning.abstract_skill(command)
        if name:
            skill = learning.find_skill(name, _params)
            if skill and skill.get("crystallized"):
                return {"level": 0, "reason":
                        "مهارة متبلورة «{}» — تنفيذ فوري بلا نموذج".format(name)}
    except Exception:
        pass
    try:
        import tools.registry as reg
        tool, _args = reg.match_command(command)
        if tool is not None:
            return {"level": 0, "reason": "أداة مباشرة «{}» — بلا نموذج".format(tool.name)}
    except Exception:
        pass

    # ============ المستوى 1 — قواعد + regex ============
    try:
        import deep_links
        if deep_links.parse(command) is not None:
            return {"level": 1, "reason": "رابط عميق معروف (قواعد نصية)"}
    except Exception:
        pass
    try:
        import planner
        if planner.parse_steps(command):
            return {"level": 1, "reason": "نمط أمر معروف (قواعد + regex)"}
    except Exception:
        pass

    # ============ المستوى 2/3 — النماذج ============
    if local_text_ok is None:
        try:
            import local_models
            local_text_ok, _why = local_models.available("text")
        except Exception:
            local_text_ok = False
    if local_text_ok:
        # المستوى 3 السحابي: مطفأ افتراضياً — يُفعَّل بـ routing.cloud_for_complex
        if bool(_cfg().get("cloud_for_complex", False)):
            return {"level": 3, "reason": "سحابي للأوامر المعقدة (مفعّل في config)"}
        return {"level": 2, "reason": "نموذج محلي Qwen2.5-1.5B للأوامر غير المعروفة"}
    return {"level": 2, "reason":
            "النموذج المحلي غير متاح حالياً — سيفشل هذا المستوى بوضوح"}


def levels_status():
    """ملخص المستويات لعرضه في --layers (12.1)."""
    try:
        import learning
        cry = len(learning.crystallized_skill_names())
    except Exception:
        cry = 0
    try:
        import tools.registry as reg
        n_tools = len(reg.get_tools())
    except Exception:
        n_tools = 0
    local_ok = False
    try:
        import local_models
        local_ok, _why = local_models.available("text")
    except Exception:
        local_ok = False
    return [
        (0, "متبلورة + أدوات مباشرة", cry > 0 or n_tools > 0,
         "{} مهارة متبلورة، {} أداة".format(cry, n_tools)),
        (1, "قواعد + regex", True, "القواعد النصية العربية جاهزة دوماً"),
        (2, "نموذج محلي 1.5B", local_ok, "" if local_ok else "النموذج/الخادم غير متاح"),
        (3, "سحابي (اختياري)", bool(_cfg().get("cloud_for_complex", False)),
         "مطفأ افتراضياً — routing.cloud_for_complex في config.json"),
    ]


def routing_report(days=7):
    """حصة كل مستوى من التنفيذات الأخيرة (من performance.log)."""
    try:
        import performance
        rows = performance._read_log()
        now = None
        import time as _t
        now = _t.time()
        window = now - days * 86400
        rows = [r for r in rows if r.get("t", 0) >= window]
        counts = {}
        for r in rows:
            counts[r.get("layer", "-")] = counts.get(r.get("layer", "-"), 0) + 1
        total = len(rows) or 1
        return {k: {"count": v, "share": round(100.0 * v / total, 1)}
                for k, v in counts.items()}
    except Exception:
        return {}
