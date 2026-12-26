# -*- coding: utf-8 -*-
"""
جسر الاتصال بين وكيل إيكو في Termux وتطبيق أندرويد (اليد والعين).
كل الاتصال محلي عبر HTTP على 127.0.0.1:8080 — لا يخرج من الهاتف إطلاقاً.

الوحدة 0 — المصادقة: كل طلب يحمل ترويسة X-Eiko-Token برمز الإقران
المحفوظ في ~/eiko/secrets.json (خارج git). بدونه يرفض الخادم الطلب (401).
الرمز يُنسخ من شاشة تطبيق إيكو ثم يُخزن بـ:
  python eiko.py --pair-token <الرمز>

شجرة العناصر هي المصدر الأساسي للمعلومات (قاعدة السرعة رقم 1):
- screen()         → ui_tree + active_package + activity + size (بلا صورة)
- screenshot()     → لقطة JPEG base64 محجوبة الحساس — فقط عند فشل الشجرة أو
                    بطلب صريح (قاعدة السرعة رقم 3).
لا يحتاج أي مكتبة خارجية — مكتبة بايثون القياسية فقط.
"""
import json
import time
import urllib.parse
import urllib.request
import urllib.error

import secrets_store

BASE = "http://127.0.0.1:8080"
TIMEOUT_GET = 30     # ثانية
TIMEOUT_POST = 60    # ثانية (لقطة الشاشة قد تحتاج وقتاً أطول قليلاً)
TOKEN_HEADER = "X-Eiko-Token"

# M4 — آخر تطبيق مفتوح (من آخر قراءة شجرة): تستعمله الفحوصات الأمنية
# لمنع اللقطات والكتابة داخل التطبيقات المحروسة.
LAST_ACTIVE_PACKAGE = ""


def auth_headers(extra=None):
    """
    ترويسات الطلب: ترويسة الرمز دائماً إن وُجد الرمز (تُقرأ من secrets.json).
    """
    headers = dict(extra or {})
    token = secrets_store.get_control_token()
    if token:
        headers[TOKEN_HEADER] = str(token)
    return headers


def _auth_error():
    """الرسالة القياسية عند رفض الخادم للطلب (401) — بلا كشف الرمز"""
    return {
        "ok": False,
        "auth_required": True,
        "error": "التطبيق يطلب رمز الإقران (401) — انسخ الرمز من شاشة تطبيق إيكو "
                 "ثم نفّذ: python eiko.py --pair-token <الرمز>",
    }


def _http_error(e):
    """تحويل خطأ HTTP إلى قاموس خطأ موحد (الـ 401 له معالجة خاصة)"""
    if e.code == 401:
        return _auth_error()
    return {"ok": False, "error": "خطأ HTTP من الخادم: {}".format(e.code)}


def _conn_error(e):
    return {"ok": False, "error": "لا يوجد اتصال بالتطبيق: {}".format(e.reason)}


def _get(path, timeout=TIMEOUT_GET):
    req = urllib.request.Request(BASE + path, headers=auth_headers())
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return _http_error(e)
    except urllib.error.URLError as e:
        return _conn_error(e)
    except (TimeoutError, OSError) as e:
        # إصلاح (الجزء 3): مهلة القراءة ترفع TimeoutError وليس URLError —
        # كانت تستثقى فوق run_task فتقطع تنفيذ الأمر كله. الآن خطأ مفهوم.
        return {"ok": False, "error": "انتهت مهلة الاتصال بالتطبيق: {}".format(e)}


def _post(path, payload, timeout=TIMEOUT_POST):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        BASE + path,
        data=data,
        headers=auth_headers({"Content-Type": "application/json"}),
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        return _http_error(e)
    except urllib.error.URLError as e:
        return _conn_error(e)
    except (TimeoutError, OSError) as e:
        # إصلاح (الجزء 3): نفس معالجة المهلة في _get — خطأ مفهوم لا استثناء يقطع المهمة
        return {"ok": False, "error": "انتهت مهلة الاتصال بالتطبيق: {}".format(e)}


def ping():
    """هل التطبيق والخادم جاهزان؟ يرجع مثل: {"ok":true,"service":true,"screen_capture":false}"""
    return _get("/ping", timeout=5)


def screen():
    """
    قراءة شجرة عناصر الشاشة الحالية كـ JSON:
    {"ok", "ui_tree", "active_package", "activity", "size", "nodes", "count"}
    بلا أي صورة — الصورة طلب منفصل تماماً.
    M4: نحدّث LAST_ACTIVE_PACKAGE (للحماية داخل التطبيقات المحروسة).
    """
    global LAST_ACTIVE_PACKAGE
    res = _get("/screen")
    if res.get("ok") and res.get("active_package"):
        LAST_ACTIVE_PACKAGE = res.get("active_package")
    return res


def screenshot(mask=True, timeout=25):
    """
    لقطة الشاشة (الخطوة 2) — JPEG مرمّزة base64 محجوبة الحقول الحساسة.
    حجب حقول كلمات المرور مفعّل افتراضياً — لا تُطلب صورة إلا بعد:
    فشل شجرة العناصر في تحديد الهدف، أو طلب المستخدم صراحة.
    يرجع: {"ok", "width", "height", "masked", "image_base64_jpeg", "source"}
    """
    try:
        return _get("/screenshot?mask=" + ("1" if mask else "0"), timeout=timeout)
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": "خطأ HTTP من الخادم: {}".format(e.code)}
    except urllib.error.URLError as e:
        return {"ok": False, "error": "لا يوجد اتصال بالتطبيق: {}".format(e.reason)}


def screen_with_screenshot():
    """
    شجرة العناصر + لقطة الشاشة في طلب واحد (?screenshot=1) —
    يُستخدم فقط في الطبقات البصرية (د/هـ) بعد استنفاد خيارات الشجرة.
    الصورة تكون محجوبة الحساس من جهة التطبيق.
    """
    return _get("/screen?screenshot=1", timeout=30)


def apps():
    """قائمة التطبيقات المثبتة القابلة للفتح"""
    return _get("/apps")


def logs():
    """آخر سجلات العمليات من داخل التطبيق"""
    return _get("/logs")


def wake_status():
    """M3 — حالة خدمة كلمة التنبيه في التطبيق (GET /wake): تشغيل، نموذج، مرات السماع…"""
    return _get("/wake")


def wake_control(action):
    """M3 — تفعيل/إيقاف/معايرة كلمة التنبيه (POST /wake): action = enable|disable|calibrate"""
    return _post("/wake", {"action": action})


def notifications(limit=10):
    """M7E — آخر الإشعارات من قارئ إشعارات التطبيق (GET /notifications)"""
    return _get("/notifications?limit={}".format(int(limit)))


def contacts(query="", limit=50, use_termux_fallback=True):
    """
    الجزء 4 — جهات الاتصال لمهارة واتساب:
    1) نقطة النهاية في التطبيق (GET /contacts) — تحتاج READ_CONTACTS ممنوحة من المستخدم.
    2) البديل بلا إذن التطبيق: termux-contact-list (يطلب إذن Termux:API نفسه).
    النتيجة: قائمة [{name, number}] — ولا يخرج أي اسم من الهاتف.
    """
    res = _get("/contacts?query={}&limit={}".format(
        urllib.parse.quote(str(query or ""), safe=""), int(limit)), timeout=15)
    if res.get("ok"):
        return res.get("contacts", [])
    if use_termux_fallback:
        try:
            import shutil
            import subprocess as _sp
            if not shutil.which("termux-contact-list"):
                return []
            out = _sp.run(["termux-contact-list"], capture_output=True, text=True,
                          timeout=20).stdout or ""
            items = json.loads(out) if out.strip() else []
            contacts = []
            for c in items if isinstance(items, list) else []:
                name = str(c.get("name", ""))
                number = str(c.get("number", ""))
                if not name or not number:
                    continue
                if query and query.lower() not in name.lower():
                    continue
                contacts.append({"name": name, "number": number})
            return contacts
        except Exception:
            return []
    return []


def do(action, args=None, timeout=TIMEOUT_POST):
    """
    تنفيذ إجراء واحد على الهاتف.
    مثال: do("tap", {"x": 540, "y": 1200})
    يرجع مثل: {"ok": true, "detail": "..."} أو {"ok": false, "error": "..."}
    """
    payload = {"action": action, "args": args or {}}
    try:
        return _post("/action", payload, timeout=timeout)
    except urllib.error.HTTPError as e:
        return {"ok": False, "error": "خطأ HTTP من الخادم: {}".format(e.code)}
    except urllib.error.URLError as e:
        return {"ok": False, "error": "لا يوجد اتصال بالتطبيق: {}".format(e.reason)}


def wait_app(timeout_seconds=8):
    """
    انتظار جاهزية التطبيق والخادم (يُستخدم عند بدء الوكيل).
    إن كان الخادم يعمل لكنه يرفض الطلب لغياب رمز الإقران (401)
    نطبع خطوات الإقران بدلاً من رسالة «غير متصل» المضللة.
    """
    for _ in range(int(timeout_seconds)):
        try:
            res = ping()
            if res.get("ok"):
                return True
            if res.get("auth_required"):
                print("التطبيق يعمل لكنه يطلب رمز الإقران (مرة واحدة فقط):")
                print("  1) افتح تطبيق «إيكو» — ستجد «رمز الإقران» في الشاشة الرئيسية.")
                print("  2) انسخه ثم نفّذ في Termux: python eiko.py --pair-token <الرمز>")
                return False
        except Exception:
            pass
        time.sleep(1)
    return False
