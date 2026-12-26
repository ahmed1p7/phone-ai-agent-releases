# -*- coding: utf-8 -*-
"""
النماذج المحلية عبر llama.cpp (الطبقتان ج و هـ):

(ج) نموذج نصي صغير محلي: Qwen2.5-1.5B-Instruct (gguf) — يقرأ شجرة الشاشة نصياً
    ويعيد قرار JSON واحد. زمنه 1-2 ثانية.
(هـ) نموذج رؤية محلي: Qwen2-VL-2B-Instruct + ملف mmproj — يعمل بلا إنترنت،
    يُستخدم فقط بعد فشل الشجرة والطبقات النصية وقبل/بدل السحابي.

كيف يعمل:
- يبحث عن ثنائي llama-server (يُبنى من المصدر في Termux — انظر README).
- إن كان الخادم يعمل على المنفذ استخدمه، وإلا شغّله في الخلفية مع النموذج.
- إن لم يوجد الثنائي أو ملف النموذج: الطبقة تُتخطى بهدوء (تُسجل في الأداء).

لا إنترنت هنا إطلاقاً: كل الاتصال مع 127.0.0.1 فقط.
"""
import json
import os
import shutil
import socket
import subprocess
import time
import urllib.request
import urllib.error

import security


def _cfg():
    return security.CONFIG


def _port_alive(port, timeout=0.4):
    """هل يوجد خادم يستمع على هذا المنفذ المحلي؟"""
    try:
        with socket.create_connection(("127.0.0.1", int(port)), timeout=timeout):
            return True
    except Exception:
        return False


def _wait_port(port, timeout_s=90):
    """انتظار جاهزية خادم بعد تشغيله (تحميل النموذج قد يأخذ وقتاً على الهاتف)"""
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        if _port_alive(port):
            return True
        time.sleep(1.0)
    return False


# حالة تشغيل الخوادم في هذه الجلسة
_started = {"text": False, "vision": False}


def available(kind):
    """
    هل الطبقة المحلية متاحة الآن؟ (kind = "text" أو "vision")
    يرجع (متاح bool, سبب_التعطل نص)
    """
    cfg = _cfg()
    binary = shutil.which(cfg.get("llama_server_cmd", "llama-server"))
    if not binary:
        return False, "لا يوجد ثنائي llama-server — ابنه من المصدر (README)"

    if kind == "text":
        model = cfg.get("local_text_model", "")
        if _port_alive(cfg.get("llama_port_text", 8081)):
            return True, ""
        if not os.path.isfile(model):
            return False, "ملف النموذج غير موجود: {} (حمّله من HF كما في README)".format(model)
        return True, ""

    if kind == "vision":
        port = cfg.get("llama_port_vision", 8082)
        if _port_alive(port):
            return True, ""
        model = cfg.get("local_vision_model", "")
        mmproj = cfg.get("local_vision_mmproj", "")
        if not os.path.isfile(model):
            return False, "ملف نموذج الرؤية غير موجود: {}".format(model)
        if not os.path.isfile(mmproj):
            return False, "ملف mmproj غير موجود: {}".format(mmproj)
        return True, ""
    return False, "نوع غير معروف"


def ensure_server(kind):
    """
    ضمان عمل خادم llama.cpp للطبقة — يبدأه إن لم يكن يعمل.
    يرجع (نجاح, سبب).
    """
    cfg = _cfg()
    ok, reason = available(kind)
    if ok and _started.get(kind):
        return True, ""
    if not ok:
        return False, reason

    binary = shutil.which(cfg.get("llama_server_cmd", "llama-server"))
    if kind == "text":
        port, model = cfg.get("llama_port_text", 8081), cfg.get("local_text_model", "")
        cmd = [binary, "-m", model, "--host", "127.0.0.1", "--port", str(port),
               "-c", "2048", "--temp", "0.1"]
    else:
        port = cfg.get("llama_port_vision", 8082)
        model = cfg.get("local_vision_model", "")
        mmproj = cfg.get("local_vision_mmproj", "")
        cmd = [binary, "-m", model, "--mmproj", mmproj, "--host", "127.0.0.1",
               "--port", str(port), "-c", "2048", "--temp", "0.1"]

    try:
        # start_new_session: يستمر الخادم بعد انتهاء أمر إيكو (يُعاد استخدامه)
        subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
    except Exception as e:
        return False, "فشل تشغيل llama-server: {}".format(e)

    if _wait_port(port, timeout_s=120):
        _started[kind] = True
        return True, ""
    return False, "انتهت مهلة انتظار llama-server (تحميل النموذج بطيء؟ جرّب مجدداً)"


def _chat(port, system, user_text, image_b64=None, timeout=120):
    """
    محادثة واحدة مع خادم llama.cpp (متوافق مع OpenAI /v1/chat/completions).
    يرجع نص الرد أو يرفع استثناء.
    """
    content = [{"type": "text", "text": user_text}]
    if image_b64:
        content.append({
            "type": "image_url",
            "image_url": {"url": "data:image/jpeg;base64," + image_b64},
        })
    payload = {
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": content},
        ],
        "temperature": 0.1,
        "max_tokens": 400,
    }
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        "http://127.0.0.1:{}/v1/chat/completions".format(port),
        data=data,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        out = json.loads(resp.read().decode("utf-8"))
    choices = out.get("choices") or []
    if not choices:
        raise RuntimeError("رد فارغ من llama.cpp")
    msg = choices[0].get("message") or {}
    return msg.get("content") or ""


_ACTIONS_HINT = """الإجراءات المتاحة فقط:
tap, long_click, swipe, scroll, type, back, home, recents, open_app,
wait, find_and_click, click_node, done.
ردك إلزامياً: JSON واحد فقط بهذه الصيغة بلا أي نص إضافي:
{"action": "...", "args": {...}, "reason": "سبب قصير بالعربية"}"""


def think_local(task, screen_json, history="", kind="text", image_b64=None):
    """
    تفكير النموذج المحلي (الطبقة ج أو هـ):
    يضمن الخادم ثم يرسل المهمة + شجرة الشاشة (+ الصورة للرؤية) ويعيد قرار JSON.
    v2 (10.3): قائمة الأدوات المتاحة تُرفق مختصرة (< 500 token) ليختار النموذج
    الأداة المناسبة بدل ابتكار إجراءات.
    """
    ok, reason = ensure_server(kind)
    if not ok:
        raise RuntimeError("الطبقة المحلية غير متاحة: {}".format(reason))
    port = _cfg().get("llama_port_text" if kind == "text" else "llama_port_vision", 8081)

    tools_line = ""
    try:
        import tools.registry as _reg
        tools_line = _reg.tools_prompt() + "\n\n"
    except Exception:
        pass

    user_text = "المهمة: {}\n\n{}{}\n\nملخص الخطوات السابقة:\n{}\n\nشجرة الشاشة الحالية (JSON):\n{}".format(
        task,
        tools_line,
        "",
        history if history else "(لا شيء بعد)",
        json.dumps(screen_json, ensure_ascii=False),
    )
    text = _chat(port, _ACTIONS_HINT, user_text, image_b64=image_b64)

    # استخراج JSON من رد النموذج الصغير — حتى لو أحاطه بكلام
    import re
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if not m:
        raise RuntimeError("النموذج المحلي لم يعد JSON: {}".format(text[:150]))
    obj = json.loads(m.group(0))
    if "action" not in obj:
        raise ValueError("الرد بلا action")
    obj.setdefault("args", {})
    obj.setdefault("reason", "")
    return obj
