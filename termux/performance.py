# -*- coding: utf-8 -*-
"""
قياس الأداء (قاعدة السرعة رقم 4):
- سجّل زمن كل طبقة لكل مهمة في logs/performance.log.
- تقرير أسبوعي: كم % من المهام حُلّت في كل طبقة، ونسبة من حققت الهدف
  (80% تحت 300ms و95% تحت ثانيتين).

سطر واحد لكل مهمة بصيغة JSON:
{"t": زمن Unix, "task": "...", "layer": "أ".."هـ", "ms": 123, "ok": true, "steps": 3, "note": "..."}
"""
import json
import os
import time

import paths

# أسماء الطبقات للعرض في التقارير
LAYERS = {
    "أ": "مهمة محفوظة (إعادة فورية)",
    "ب": "شجرة العناصر + بحث نصي",
    "ج": "نموذج نصي محلي (Qwen2.5-1.5B)",
    "د": "رؤية سحابية (Gemini Flash)",
    "هـ": "رؤية محلية (Qwen2-VL-2B)",
    # الميزة 2 — مسار الروابط العميقة المحلية (اتصال/واتساب/رسائل/مشاركة/رابط)
    "رابط": "رابط عميق محلي (اتصال/واتساب/رسائل/مشاركة)",
    # v2 القسم 7.4 — المستوى 0: مهارة متبلورة بلا أي نموذج (0 token)
    "متبلورة": "مهارة متبلورة (crystallized_skill — 0 نموذج)",
    # v2 القسم 10 — أدوات الجهاز (بطارية/كشاف/منبه/حافظة/إشعارات...)
    "أداة": "أداة جهاز مباشرة (Termux:API أو التطبيق)",
    # v2 القسم 11 — الاستباقية
    "استباقية": "اقتراح استباقي أو إجراء مجدول",
    # مهارات موجودة من قبل توثَّق في السجل بنفس الآلية
    "واتساب": "مهارة واتساب الكاملة (تأكيد + زر إرسال)",
    "-": "لم تنجح أي طبقة / تعذر التنفيذ",
}


def extended_report_lines(wake=None, asr_results=None, daemon_status=None,
                          apps=None, app_stats=None):
    """
    M8 — أقسام إضافية للتقرير (دالة نقية: تأخذ القواميس وترجع سطور):
    كلمة التنبيه (مرات السماع/التسليم ونسبة الإفادة)، الوكيل الدائم،
    محركات الصوت (آخر قياس)، سجل التطبيقات ونسب نجاح الأوامر داخلها.
    """
    lines = []
    lines.append("مؤشرات الصوت والاستمرارية (M8):")
    if wake:
        hits = int(wake.get("hits", 0) or 0)
        sent = int(wake.get("commands_sent", 0) or 0)
        rate = (100.0 * sent / hits) if hits else 0.0
        lines.append("  كلمة التنبيه: {} سماع، {} أمر سُلّم ({:.0f}% إفادة)".format(
            hits, sent, rate))
        if wake.get("battery_pct") is not None:
            lines.append("  بطارية الجهاز: {}%{}".format(
                wake.get("battery_pct"),
                " — كلمة التنبيه معطلة مؤقتاً (أقل من الحد)" if wake.get("battery_low") else ""))
        if wake.get("last_error"):
            lines.append("  آخر خطأ في كلمة التنبيه: {}".format(wake.get("last_error")))
    else:
        lines.append("  كلمة التنبيه: غير متاحة الآن (التطبيق غير متصل أو الخدمة متوقفة)")
    if asr_results:
        for name, r in asr_results.items():
            if isinstance(r, dict) and int(r.get("n", 0)) > 0:
                lines.append("  محرك «{}»: دقة {:.0f}% — متوسط زمن {}ms ({} عبارات)".format(
                    name, float(r.get("accuracy", 0)) * 100.0,
                    int(r.get("latency_ms", 0)), int(r.get("n", 0))))
    else:
        lines.append("  محركات الصوت: لم تُقس بعد — python eiko.py --asr-test")
    if daemon_status:
        lines.append("  الوكيل الدائم: {} — أوامر منفذة {}{}".format(
            "يعمل" if daemon_status.get("running") else "متوقف",
            daemon_status.get("commands_done", 0),
            " — منذ " + time.strftime("%H:%M", time.localtime(daemon_status["started_at"]))
            if daemon_status.get("started_at") else ""))
    else:
        lines.append("  الوكيل الدائم: متوقف — python eiko.py --daemon-start")
    if apps:
        lines.append("  سجل التطبيقات: {} تطبيقاً ({})".format(
            apps.get("total", 0),
            "، ".join("{}: {}".format(k, v) for k, v in list((apps.get("categories") or {}).items())[:4])))
    if app_stats:
        best = sorted(app_stats.items(), key=lambda kv: -kv[1].get("runs", 0))[:3]
        pieces = []
        for pkg, s in best:
            runs = int(s.get("runs", 0)) or 1
            pieces.append("{}: {:.0f}%".format(pkg, 100.0 * int(s.get("ok", 0)) / runs))
        lines.append("  أعلى التطبيقات استخداماً (نسبة نجاح أوامرها): " + "، ".join(pieces))
    return lines


def log_run(task, layer, ms, ok, steps=0, note=""):
    """تسجيل مهمة واحدة: أي طبقة حلّتها وكم أخذت"""
    paths.ensure_dirs()
    try:
        with open(paths.PERF_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "t": round(time.time(), 3),
                "task": task,
                "layer": layer,
                "ms": int(ms),
                "ok": bool(ok),
                "steps": int(steps),
                "note": note,
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass  # السجل مهم لكنه لا يوقف العمل أبداً


def log_battery(pct, charging=False, voice_paused=False):
    """v2 12.3 — استهلاك البطارية في نفس السجل (سطر مستقل كل فحص)"""
    if pct is None:
        return
    paths.ensure_dirs()
    try:
        with open(paths.PERF_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "t": round(time.time(), 3),
                "battery_pct": int(pct),
                "charging": bool(charging),
                "voice_paused": bool(voice_paused),
                "note": "battery",
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass


def _read_log():
    rows = []
    try:
        with open(paths.PERF_LOG, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return rows


def report(days=7, target_fast=300, target_ok=2000):
    """
    تقرير الأسبوع: نسبة المهام المحلولة في كل طبقة + الهدف.
    يرجع قاموس الإحصائيات ويطبع ملخصاً عربياً.
    """
    now = time.time()
    window = now - days * 86400
    rows = [r for r in _read_log() if r.get("t", 0) >= window]

    if not rows:
        print("لا توجد بيانات أداء خلال {} الأيام الأخيرة.".format(days))
        return {"total": 0}

    total = len(rows)
    per_layer = {}
    for r in rows:
        per_layer.setdefault(r.get("layer", "-"), {"count": 0, "ok": 0, "ms_sum": 0, "fast": 0})
        st = per_layer[r.get("layer", "-")]
        st["count"] += 1
        st["ok"] += 1 if r.get("ok") else 0
        st["ms_sum"] += int(r.get("ms", 0))
        st["fast"] += 1 if r.get("ms", 0) <= target_ok else 0

    fast300 = sum(1 for r in rows if r.get("ms", 0) <= target_fast)
    fast2s = sum(1 for r in rows if r.get("ms", 0) <= target_ok)
    ok_count = sum(1 for r in rows if r.get("ok"))

    print("=" * 56)
    print("تقرير أداء إيكو — آخر {} أيام ({} مهمة)".format(days, total))
    print("=" * 56)
    print("{:<6} {:<28} {:>6} {:>8} {:>10}".format(
        "طبقة", "الاسم", "عدد", "الحل %", "متوسط ms"))
    for layer in ["أ", "ب", "ج", "د", "هـ", "رابط", "واتساب", "-"]:
        st = per_layer.get(layer)
        if not st:
            continue
        name = LAYERS.get(layer, layer)
        pct = 100.0 * st["count"] / total
        avg = st["ms_sum"] // max(1, st["count"])
        print("{:<6} {:<28} {:>6} {:>7.0f}% {:>10}".format(
            layer, name[:26], st["count"], pct, avg))
    print("-" * 56)
    print("نسبة المهام المُحلّة: {:.0f}%".format(100.0 * ok_count / total))
    print("تحت {}ms: {:.0f}% (الهدف 80%)".format(target_fast, 100.0 * fast300 / total))
    print("تحت {}ms: {:.0f}% (الهدف 95%)".format(target_ok, 100.0 * fast2s / total))
    print("=" * 56)

    return {
        "total": total,
        "per_layer": {
            layer: {
                "count": st["count"],
                "share": round(100.0 * st["count"] / total, 1),
                "ok": st["ok"],
                "avg_ms": st["ms_sum"] // max(1, st["count"]),
            } for layer, st in per_layer.items()
        },
        "under_300ms": round(100.0 * fast300 / total, 1),
        "under_2000ms": round(100.0 * fast2s / total, 1),
        "solved": round(100.0 * ok_count / total, 1),
    }
