# -*- coding: utf-8 -*-
"""
v2 القسم 10.1 — الواجهة الموحدة للأدوات:

class Tool:
    name, description, parameters_schema, execute(args) -> dict,
    requires_permission (اسم الأذن أو None), sensitive (يحتاج موافقة صريحة).

run_tool(tool, args):
    حاجز سلوكي (behavior_guard) → موافقة صريحة (consent) → تنفيذ →
    سجلات (audit.log + episodic_memory + performance layer «أداة»).
الأدوات الحساسة (اتصال/رسائل/كشاف/إعدادات) تطلب موافقة أول مرة لكل نطاق
(القسم 13.1) — والتصريح الدائم بعد 3 موافقات.
"""
import json
import shutil
import subprocess
import time


class Tool:
    """واجهة موحدة لكل أداة جهاز (قسم 10.1)"""
    name = ""
    description = ""
    parameters_schema = {}
    requires_permission = None  # صلاحية أندرويد إن لزمت (للعرض فقط)
    sensitive = False           # أداة حساسة → موافقة صريحة (consent.py)

    def execute(self, args):
        raise NotImplementedError

    def spec(self):
        """مواصفة مختصرة للنموذج المحلي (10.3)"""
        return {"name": self.name, "description": self.description,
                "parameters": self.parameters_schema}


def termux_available():
    """هل Termux:API متاح عموماً؟ (يفحص وجود أوامر termux-* في PATH)"""
    return bool(shutil.which("termux-battery-status"))


def run_termux(cmd, timeout=15, stdin_text=None):
    """تشغيل أمر Termux:API موحد: يرجع dict {ok, stdout, error}"""
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                           input=stdin_text)
        if p.returncode != 0:
            return {"ok": False, "stdout": "",
                    "error": (p.stderr or p.stdout or "").strip() or
                             "فشل الأمر: " + " ".join(cmd[:2])}
        return {"ok": True, "stdout": p.stdout or "", "error": ""}
    except FileNotFoundError:
        return {"ok": False, "stdout": "",
                "error": "الأمر غير مثبت: {} — ثبّت Termux:API (pkg install termux-api)".format(
                    cmd[0])}
    except subprocess.TimeoutExpired:
        return {"ok": False, "stdout": "", "error": "انتهت مهلة الأمر: {}".format(cmd[0])}


def phone_action(action, args):
    """تنفيذ إجراء عبر تطبيق إيكو (نفس قناة X-Eiko-Token دائماً)."""
    try:
        import phone
        return phone.do(action, args)
    except Exception as e:
        return {"ok": False, "error": "تعذر الاتصال بتطبيق إيكو: {}".format(e)}


def _tool_enabled():
    try:
        import security
        return bool((security.CONFIG.get("features") or {}).get("tools", True))
    except Exception:
        return True


def run_tool(tool, args, confirm_fn=None, task_text=""):
    """
    تنفيذ أداة عبر الحاجز الكامل (قسم 13): سلوك → موافقة → تنفيذ → سجلات.
    يرجع dict النتيجة (نفس اصطلاح التطبيق {ok/detail/error}).
    """
    args = args or {}
    t0 = time.time()
    if not _tool_enabled():
        return {"ok": False, "error": "طبقة الأدوات معطلة (features.tools=false)"}

    # الحاجز السلوكي (13.2): حلقة تكرار/بحث زائد/أداة محظورة
    try:
        import behavior_guard
        block = behavior_guard.pre(tool.name)
        if block:
            return {"ok": False, "error": "أوقفني الحاجز السلوكي: " + block}
    except ImportError:
        pass
    except Exception:
        pass

    # الموافقة الصريحة (13.1): الأدوات الحساسة أول مرة لكل نطاق
    try:
        import consent
        allowed = consent.check(tool.name, scope=str(args.get("scope", "")),
                                confirm_fn=confirm_fn, prompt_extra=str(args))
        if not allowed:
            return {"ok": False, "error": "رفض المستخدم أو بحاجة موافقة أولاً"}
    except ImportError:
        pass
    except Exception:
        pass

    # التنفيذ نفسه
    try:
        result = tool.execute(args)
    except Exception as e:
        result = {"ok": False, "error": "خطأ في الأداة {}: {}".format(tool.name, e)}
    ok = bool(result.get("ok"))
    ms = (time.time() - t0) * 1000

    # السجلات: أداء + عرضية + تدقيق
    try:
        import performance
        performance.log_run(task_text or ("أداة: " + tool.name), "أداة", ms, ok,
                            1, tool.name)
    except Exception:
        pass
    try:
        import memory_layers
        memory_layers.record_episode("أداة: {} {}".format(tool.name, json.dumps(
            args, ensure_ascii=False)), {"success": ok},
            context={"layer": "أداة", "tool": tool.name})
    except Exception:
        pass
    try:
        import audit
        audit.log(tool.name, args, ok, result.get("detail") or result.get("error", ""))
    except Exception:
        pass

    # الحاجز السلوكي: تسجيل ما بعد التنفيذ
    try:
        import behavior_guard
        behavior_guard.post(tool.name, ok)
    except Exception:
        pass
    return result
