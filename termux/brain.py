# -*- coding: utf-8 -*-
"""
طبقة الرؤية السحابية (د) — استدعاء LLM خارجي اختياري تماماً (الخطوة 1).

⚠️ ليس في مسار التشغيل الافتراضي:
  - هذه الوحدة تُستدعى فقط إذا فشلت الطبقات المحلية (أ-ج) وكان
    cloud_vision مفعّلاً في config.json (افتراضياً false)،
  - أو في «وضع التدريب» من training/ (اختياري).
لا يوجد أي مفتاح API داخل الكود أو الملفات — يُقرأ من متغير البيئة فقط:
  GEMINI_API_KEY
ويمكن تغيير النموذج بمتغير البيئة: export EIKO_MODEL="gemini-2.0-flash"

قبل أي إرسال صورة إلى هنا: تكون قد حُجبت حقول كلمات المرور من جهة التطبيق،
وُسجّل سبب استخدام الصورة في logs/performance.log.
"""
import base64
import json
import os
import re
import urllib.request
import urllib.error

MODEL = os.environ.get("EIKO_MODEL", "gemini-2.5-flash")
API_KEY = os.environ.get("GEMINI_API_KEY", "")
API_URL = "https://generativelanguage.googleapis.com/v1beta/models"

ACTIONS_DOC = """
الإجراءات المتاحة (اسم الإجراء + وسائطه):
- tap: {"x": عدد, "y": عدد} → نقرة على إحداثيات بالبكسل
- long_click: {"x": عدد, "y": عدد} → ضغط مطوّل
- swipe: {"x1": عدد, "y1": عدد, "x2": عدد, "y2": عدد, "duration": ميلي ثانية اختياري} → سحب
- scroll: {"direction": "up" أو "down" أو "left" أو "right"} → تمرير الشاشة
  ("down" تعني إظهار المحتوى الذي هو أسفل — أي إنزال الإصبع لأعلى)
- type: {"text": "..."} → كتابة نص في حقل الكتابة المفتوح (يدعم العربية)
- back: {} → زر الرجوع
- home: {} → زر الرئيسية
- recents: {} → قائمة التطبيقات الأخيرة
- open_app: {"app": "اسم التطبيق أو اسم الحزمة"} → فتح تطبيق
- screenshot: {} → التقاط صورة الشاشة (ستُرفق لك في الخطوة التالية)
- wait: {"ms": 1000} → انتظار قبل الخطوة التالية
- find_and_click: {"text": "النص الظاهر على الزر أو العنصر"} → بحث ثم نقر — الطريقة المفضلة للنقر
- click_node: {"id": رقم العنصر من شجرة الشاشة} → نقر عنصر بمعرفه
- done: {"success": true أو false, "detail": "ملخص بالعربية"} → إعلان انتهاء المهمة
"""

SYSTEM_PROMPT = """أنت «إيكو»: وكيل ذكي يتحكم بهاتف أندرويد عبر إجراءات.
ستصلك في كل مرة: المهمة المطلوبة، شجرة عناصر الشاشة الحالية بصيغة JSON،
ملخص الخطوات السابقة، وقائمة التطبيقات المتاحة.
مهمتك: اختيار إجراء واحد فقط تنفذه الآن، أو إعلان انتهاء المهمة.

الصيغة الإلزامية لردك — JSON واحد فقط، بلا أي نص خارجه:
{"action": "اسم_الإجراء", "args": {وسائط الإجراء}, "reason": "سبب قصير بالعربية"}

قواعد صارمة:
1. ردّ JSON صالح فقط — لا شرح، لا Markdown، لا أسوار كود، لا نص قبل أو بعد.
2. الإحداثيات بالبكسل ضمن أبعاد الشاشة المرفقة في "size".
3. للنقر على عنصر ظاهر فضّل find_and_click بـ text المطابق له، أو click_node بالمعرف id — أدق من tap العشوائي.
4. للكتابة استخدم type فقط (نص عربي أو إنجليزي)، وبعد نقر حقل الكتابة انتظر أولاً: wait بـ 800 ميلي ثانية.
5. بعد open_app انتظر 1000-1500 ميلي ثانية حتى يفتح التطبيق.
6. إذا فشل إجراء جرّب بديلاً منطقياً: scroll ثم إعادة find_and_click، أو back للتراجع.
7. لا تخترع إجراءات غير القائمة أعلاه، ولا تخترع وسائط غير المذكورة.
8. لا تطلب لقطة الشاشة إلا إذا كانت شجرة العناصر غير كافية — الصورة آخر خيار.
9. عند اكتمال المهمة أو استحالتها: done مع success (true/false) وdetail بالعربية.
""" + ACTIONS_DOC + """
صيغة شجرة الشاشة:
{"ok":true, "ui_tree":[{"id":رقم,"text":"...","desc":"...","res":"...","c":[س_x,س_y],
 "clickable":true,"editable":true,"password":true}], "active_package":"...", "activity":"...", "size":[w,h],
 "nodes":[... نفس العناصر بتفاصيل كاملة ...]}
- c = مركز العنصر (هذه إحداثيات النقر).
- password:true يعني حقلاً حساساً (كلمة مرور) — لا تُظهر محتواه في ردودك.
"""


def _check_key():
    if not API_KEY:
        raise RuntimeError(
            "مفتاح GEMINI_API_KEY غير موجود.\n"
            "هذه الطبقة اختيارية ومطفأة افتراضياً. لتفعيل وضع التدريب السحابي فقط:\n"
            "  1) خذ مفتاحاً مجانياً من https://aistudio.google.com\n"
            "  2) echo 'export GEMINI_API_KEY=\"المفتاح_هنا\"' >> ~/.bashrc\n"
            "  3) source ~/.bashrc"
        )


def _post_json(payload, timeout=60):
    url = "{}/{}:generateContent?key={}".format(API_URL, MODEL, API_KEY)
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url, data=data, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = ""
        try:
            detail = e.read().decode("utf-8", "replace")[:300]
        except Exception:
            pass
        raise RuntimeError("خطأ من Gemini ({}): {}".format(e.code, detail))


def _extract_text(resp):
    cands = resp.get("candidates") or []
    if not cands:
        raise RuntimeError("لم يرجع النموذج رداً (قد يكون حجب المحتوى)")
    parts = (cands[0].get("content") or {}).get("parts") or []
    return "".join(p.get("text", "") for p in parts)


def _clean_json_text(text):
    """إزالة أسوار الكود إن وُجدت ثم استخراج JSON"""
    clean = text.strip()
    clean = re.sub(r"^```(json)?\s*", "", clean)
    clean = re.sub(r"\s*```$", "", clean)
    return clean.strip()


def think(task, screen_json, history="", image_path=None, apps_line=""):
    """
    تفكير الرؤية السحابية: يأخذ المهمة + الشاشة + ملخص الخطوات،
    ويعيد قراراً: {"action": "...", "args": {...}, "reason": "..."}
    """
    _check_key()

    text_part = "المهمة: {}\n\n{}\n\nملخص الخطوات السابقة:\n{}\n\nشجرة الشاشة الحالية (JSON):\n{}".format(
        task,
        apps_line if apps_line else "",
        history if history else "(لا شيء بعد)",
        json.dumps(screen_json, ensure_ascii=False),
    )
    parts = [{"text": text_part}]
    if image_path:
        with open(image_path, "rb") as f:
            parts.append({
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(f.read()).decode("ascii"),
                }
            })

    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "temperature": 0.1,
            "maxOutputTokens": 1024,
            "response_mime_type": "application/json",
        },
    }

    last_error = None
    for attempt in range(2):  # محاولة + إعادة محاولة واحدة عند رد غير صالح
        resp = _post_json(payload)
        text = _extract_text(resp)
        try:
            obj = json.loads(_clean_json_text(text))
            if "action" not in obj:
                raise ValueError("الرد بلا action")
            obj.setdefault("args", {})
            obj.setdefault("reason", "")
            return obj
        except (ValueError, json.JSONDecodeError) as e:
            last_error = e
    raise RuntimeError("النموذج لم يعد JSON صالحاً: {}".format(text[:200]))


def verify(task, screen_json):
    """
    التحقق النهائي: هل تحققت المهمة فعلاً على الشاشة الأخيرة؟
    يرجع: {"success": true/false, "summary": "شرح بالعربية"}
    """
    _check_key()
    prompt = (
        "المهمة الأصلية: {}\n\n"
        "شجرة الشاشة النهائية بعد انتهاء التنفيذ:\n{}\n\n"
        "هل تبدو المهمة منجزة الآن بناءً على ما ظهر في الشاشة؟\n"
        'أعد JSON فقط بالصيغة: {{"success": true, "summary": "شرح قصير بالعربية"}}'
    ).format(task, json.dumps(screen_json, ensure_ascii=False))

    payload = {
        "system_instruction": {"parts": [{"text": "أنت مدقق منطقي. ترجع JSON فقط بلا أي نص إضافي."}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "maxOutputTokens": 256,
            "response_mime_type": "application/json",
        },
    }
    resp = _post_json(payload)
    text = _clean_json_text(_extract_text(resp))
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        obj = json.loads(m.group(0)) if m else {"success": False, "summary": "تعذر التحقق"}
    return {
        "success": bool(obj.get("success")),
        "summary": str(obj.get("summary", "")),
    }
