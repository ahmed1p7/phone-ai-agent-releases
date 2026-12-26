# -*- coding: utf-8 -*-
"""
الوكيل الدائم لإيكو (M2) — إيكو دائماً في الخلفية:

- نقطة النهاية الموثقة للجسر مع التطبيق (M3): POST /wake-command على
  127.0.0.1:8090 بنفس رمز الإقران — 401 بدونه. هذا هو اسم المسار الموحد
  الوحيد بين WakeWordService.kt وهذا الملف (توثيق كامل في README):
    جسم الطلب : {"text": "…", "audio_base64_wav": "…", "await": true, "source": "wake"}
    الرد      : {"ok": true, "queued": true} أو (مع await) {"ok": true, "summary": "…"}
  المسارات القديمة/غير المعروفة تُرد بـ 404 JSON — لا ردّ فارغ أبداً.
- فحص سريع بلا رمز: GET /health و GET /ping (يستعملهما --doctor والفحص اليدوي).
- نقاط إضافية للإيقاف الطارئ: POST /cancel (إلغاء الأمر الجاري) و POST /shutdown
  (إيقاف الوكيل نظيفاً — يراه المشرف فينظف الإشعار وقفل الإيقاظ).
- نبضات وملف حالة (daemon_status.json) يقرأه --daemon-status، وفحص فعلي
  للتطبيق (GET /ping على 8080 بالرمز) كل tick وتحديث app_connected.
- سجلات عبر logging إلى مسار مطلق ~/eiko-daemon.log (يعمل حتى لو شُغّل
  الوكيل بلا المشرف) مع stack trace لكل استثناء غير معالج.
- كتم الصوت تلقائياً عند بطارية <15% (voice_battery_min في config).

المشرف (eiko-daemon.sh) — خارج بايثون — يمسك: قفل الإيقاظ، الإشعار المثبت
بزرّي الإيقاف (الوكيل + كلمة التنبيه)، إعادة التشغيل إن انهجرت العملية.
"""
import hmac
import json
import logging
import os
import queue
import shutil
import signal
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections import deque

import http.server

import cancel as cancel_mod
import paths
import phone
import secrets_store
import security
from matcher.normalize import normalize

HERE = os.path.dirname(os.path.abspath(__file__))
STOP_FILE = os.path.join(HERE, ".eiko_stop")
PID_FILE = os.path.join(HERE, ".daemon.pid")
STATUS_PATH = os.path.join(paths.DATA_DIR, "daemon_status.json")

TOKEN_HEADER = "X-Eiko-Token"

# إصدار واجهة الجسر — يظهر في /health ويقارنه --doctor: وكيل قديم بلا
# /health أو بإصدار مختلف يعني ملفات هاتف غير محدّثة (git pull) أو عملية عالقة.
API_VERSION = "wake-command-1"

# إصلاح (الجزء 3): SIGTERM كان يُبتلع — المعالج لا يفعل شيئاً وبايثون (PEP 475)
# تعيد time.sleep النوم بعد الإشارة، فكان python eiko.py --daemon-stop
# ترسل SIGTERM ولا يتوقف الوكيل إلا عبر ملف التوقف فقط. الآن الإشارة ترفع
# حدثاً تفحصه الحلقة وتتوقف فوراً بنظافة.
TERM_EVENT = threading.Event()


# ================= السجلات =================

LOG = logging.getLogger("eiko.daemon")
LOG.addHandler(logging.NullHandler())


def log_path():
    """مسار سجل الوكيل المطلق (قابل للتوجيه بمتغير البيئة للاختبارات)"""
    env = os.environ.get("EIKO_DAEMON_LOG", "")
    if env:
        return env
    home = os.path.expanduser("~")
    if home and os.path.isdir(home):
        return os.path.join(home, "eiko-daemon.log")
    return os.path.join(paths.DATA_DIR, "eiko-daemon.log")


def setup_logging():
    """تهيئة السجل: ملف مطلق + stdout معاً — تستدعى مرة عند بدء الوكيل"""
    if any(isinstance(h, logging.FileHandler) for h in LOG.handlers):
        return  # سبقت تهيئته — لا معالجات مكررة
    p = log_path()
    try:
        os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    except Exception:
        pass
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s")
    try:
        fh = logging.FileHandler(p, encoding="utf-8")
        fh.setFormatter(fmt)
        LOG.addHandler(fh)
    except Exception:
        pass  # بيئة بلا بيت قابل للكتابة — stdout فقط
    sh = logging.StreamHandler()
    sh.setFormatter(fmt)
    LOG.addHandler(sh)
    LOG.setLevel(logging.INFO)
    return LOG


def handle_sigterm(signum, frame):
    """معالج SIGTERM — يرفع حدث التوقف للتحقق في حلقة الوكيل (دالة قابلة للاختبار)"""
    TERM_EVENT.set()


# إصلاح (الجزء 3): حد أقصى لحجم جسم الطلب — Content-Length بلا حد كان يسمح
# لطلب محلي ضخم بمصّ الذاكرة (8MB تتصف استخدامنا: صوت 8 ثوان ≈ 0.5MB)
MAX_BODY_BYTES = 8 * 1024 * 1024

# إعدادات الجلسة المستمرة (القيم الافتراضية — تُقرأ من config.json)
DEFAULT_SESSION = {
    "enabled": True,
    "idle_timeout_seconds": 30,
    "max_session_minutes": 15,
    "stop_phrases": ["توقف", "انتهيت", "خلصت", "stop", "done", "cancel"],
    "anti_loop_max_similar": 3,
}
AWAIT_TIMEOUT_S = 180.0   # أقصى انتظار لنتيجة أمر في وضع await


def session_config():
    """قراءة إعدادات الجلسة المستمرة من config.json (مدموجة مع الافتراضيات)"""
    cfg = {}
    try:
        user_cfg = security.CONFIG.get("continuous_session") or {}
        if isinstance(user_cfg, dict):
            cfg = user_cfg
    except Exception:
        cfg = {}
    merged = dict(DEFAULT_SESSION)
    merged.update({k: v for k, v in cfg.items() if v is not None})
    return merged


def is_stop_phrase(text):
    """هل هذا نص إيقاف جلسة الاستماع؟ («توقف» / «انتهيت» / stop …)"""
    if not text:
        return False
    n = normalize(str(text))
    phrases = [str(p) for p in session_config().get("stop_phrases", [])]
    return any(normalize(p) and normalize(p) in n for p in phrases)


# ================= حالة الوكيل =================

def write_status(**fields):
    """دمج حقول في ملف الحالة (مع ختم زمني) — لا يفشل أبداً"""
    st = read_status()
    st.update(fields)
    st["ts"] = time.time()
    try:
        os.makedirs(paths.DATA_DIR, exist_ok=True)
        with open(STATUS_PATH, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
    except Exception:
        pass
    return st


def read_status():
    """قراءة ملف الحالة — قاموس فارغ عند غيابه/تلفه"""
    try:
        with open(STATUS_PATH, "r", encoding="utf-8") as f:
            st = json.load(f)
            return st if isinstance(st, dict) else {}
    except Exception:
        return {}


def pid_alive(pid):
    """هل العملية حية؟ (بلا إشارة — kill(pid, 0))"""
    try:
        os.kill(int(pid), 0)
        return True
    except (TypeError, ValueError, OSError):
        return False


def touch_stop():
    """ملف التوقف — يراه المشرف والوكيل فينهيان بترتيب"""
    try:
        with open(STOP_FILE, "w", encoding="utf-8") as f:
            f.write("stop")
    except Exception:
        pass


def stop_requested():
    try:
        return os.path.exists(STOP_FILE)
    except Exception:
        return False


def clear_stop():
    try:
        os.remove(STOP_FILE)
    except OSError:
        pass


# ================= فحص التطبيق (إصلاح الجذر) =================

def app_ping(timeout_hint=None):
    """
    فحص فعلي للتطبيق: GET /ping على 8080 برمز الإقران — لا استثناءات أبداً.
    (إصلاح الجذر: كان daemon.py يستدعي phone.ping() بلا «import phone» فكان
    NameError يُبتلع كل نبضة وتبقى الحالة «غير متصل» مهما كان التطبيق حياً.)
    """
    try:
        res = phone.ping()
        return bool(isinstance(res, dict) and res.get("ok"))
    except Exception as e:
        LOG.warning("فحص التطبيق فشل: %s", e)
        return False


# ================= البطارية (M2/M3) =================

def parse_battery(text):
    """قراءة النسبة من JSON الخاص بـ termux-battery-status — دالة نقية"""
    try:
        pct = json.loads(text).get("percentage")
        return int(float(pct))
    except Exception:
        return None


def battery_pct(timeout=10):
    """النسبة الآن عبر termux-battery-status — None عند غياب الأداة"""
    if not shutil.which("termux-battery-status"):
        return None
    try:
        out = subprocess.run(["termux-battery-status"], capture_output=True,
                             text=True, timeout=timeout)
        return parse_battery(out.stdout or "")
    except Exception:
        return None


def voice_paused(pct, threshold=15):
    """كتم الصوت عند بطارية منخفضة (M2) — وكلمة التنبيه معطلة كذلك (M3)"""
    if pct is None:
        return False
    return pct < threshold


# ================= تهدئة إعادة تشغيل المشرف =================

def restart_delay(prev_delay, ran_seconds, base=5, cap=3600):
    """
    تهدئة صاعدة بين إعادات التشغيل (حماية من دوران الانهيار):
    - العملية صحِبت فوق دقيقتين → إعادة الضبط للأساس (انهيار جديد وليس دوراناً).
    - انهارت بسرعة → ضاعف التهدئة بسقف ساعة.
    """
    if ran_seconds >= 120:
        return int(base)
    d = prev_delay * 2
    if d > cap:
        d = cap
    return max(int(d), int(base))


# ================= أدوات عميل HTTP للمنفذ 8090 (لـ --doctor و CLI) =================

def http_get_json(url, timeout=2.0, headers=None):
    """GET سريع يرجع JSON — لا يستثني أبداً (يفشل بصمت بقاموس خطأ)"""
    req = urllib.request.Request(url, headers=dict(headers or {}))
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            try:
                return json.loads(r.read().decode("utf-8") or "{}")
            except Exception:
                return {"ok": False, "error": "رد غير JSON من {}".format(url)}
    except urllib.error.HTTPError as e:
        return {"ok": False, "http": e.code}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def http_post_json(url, payload, timeout=3.0, headers=None):
    """POST صغير يرجع JSON — لا يستثني أبداً (يستعمله --shutdown)"""
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    hdrs = dict(headers or {})
    hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            try:
                return json.loads(r.read().decode("utf-8") or "{}")
            except Exception:
                return {"ok": False, "error": "رد غير JSON من {}".format(url)}
    except urllib.error.HTTPError as e:
        return {"ok": False, "http": e.code}
    except Exception as e:
        return {"ok": False, "error": str(e)}


def daemon_base():
    """عنوان نقطة نهاية الوكيل (منفذ config الافتراضي 8090)"""
    try:
        port = int(security.CONFIG.get("daemon_port", 8090))
    except Exception:
        port = 8090
    return "http://127.0.0.1:%d" % port


def daemon_token_headers():
    """ترويسة الرمز لطلبات الوكيل نفسه (من ملف الأسرار — لا تُطبع أبداً)"""
    tok = secrets_store.get_control_token()
    return {TOKEN_HEADER: str(tok)} if tok else {}


def port_busy(port, host="127.0.0.1"):
    """هل المنفذ محجوز؟ (فحص اتصال TCP سريع — للتحقق قبل بدء الوكيل)"""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        s.connect((host, int(port)))
        return True   # شيء يستمع على المنفذ فعلاً
    except Exception:
        return False
    finally:
        try:
            s.close()
        except Exception:
            pass


def stop_process(pid, grace=5.0):
    """
    إيقاف عملية بالنظافة: SIGTERM → انتظار grace ثانية → SIGKILL.
    يرجع True فقط إن ماتت فعلاً. (إصلاح: كان الإيقاف يرسل SIGTERM وينتظر 8
    ثوان بلا تصعيد — النسخة القديمة من الوكيل لا تموت بـ SIGTERM أصلاً.)
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 1:
        return False
    if not pid_alive(pid):
        return True
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        pass
    deadline = time.time() + float(grace)
    while time.time() < deadline:
        if not pid_alive(pid):
            return True
        time.sleep(0.5)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    time.sleep(0.5)
    return not pid_alive(pid)


def kill_stale_daemons(include_own=False):
    """
    قتل أي عملية «eiko.py --daemon» عالقة (ps ثم pkill -f احتياطاً).
    يرجع قائمة PID ما قُتل — العملية الحالية نفسها مستثناة بلا include_own.
    """
    me = os.getpid()
    killed = []
    out = ""
    try:
        out = subprocess.run(["ps", "-ef"], capture_output=True,
                             text=True, timeout=5).stdout or ""
    except Exception:
        out = ""
    seen = set()
    for line in out.splitlines():
        if "grep" in line or "eiko.py --daemon" not in line:
            continue
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            p = int(parts[1])
        except ValueError:
            continue
        if p in seen:
            continue
        seen.add(p)
        if p == me and not include_own:
            continue
        if stop_process(p):
            killed.append(p)
    # احتياط أخير إن لم ينفع ps (صيغ مختلفة):
    if not killed and shutil.which("pkill"):
        try:
            subprocess.run(["pkill", "-f", "eiko.py --daemon"],
                           capture_output=True, timeout=5)
        except Exception:
            pass
    return killed


def daemon_log_tail(lines=3):
    """آخر أسطر سجل الوكيل (لـ --doctor) — نص فارغ إن غاب السجل"""
    try:
        p = log_path()
        if not os.path.exists(p):
            return 0, ""
        size = os.path.getsize(p)
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
        tail = "\n".join([l for l in content.strip().splitlines() if l.strip()][-int(lines):])
        return size, tail
    except Exception:
        return 0, ""


# ================= نقطة نهاية الأوامر =================

class _CommandHandler(http.server.BaseHTTPRequestHandler):
    """
    خادم الجسر — كل مسار يرد JSON دائماً (لا ردّ فراغ أبداً):
    - GET  /health /ping          : بلا رمز — فحص سريع (200 JSON دائماً).
    - GET  /status /config        : برمز الإقران (401 بدونه).
    - POST /wake-command          : برمز — أمر من التطبيق (نص أو صوت، await اختياري).
    - POST /cancel /shutdown      : برمز — إيقاف طارئ للأمر الجاري / للوكيل كله.
    - أي مسار آخر (GET أو POST)   : 404 {"error":"not_found"} — أو 401 إن غاب الرمز.
    - أي استثناء داخل معالج      : 500 {"error":"internal"} + stack trace في السجل.
    """
    server_version = "EikoDaemon/" + API_VERSION

    def _authorized(self):
        expected = secrets_store.get_control_token()
        provided = self.headers.get(TOKEN_HEADER)
        if not expected or not provided:
            return False
        # مقارنة بزمن ثابت — نفس مبدأ TokenGate في تطبيق أندرويد
        return hmac.compare_digest(str(expected).encode("utf-8"),
                                   str(provided).encode("utf-8"))

    def _reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _unauthorized(self):
        self._reply(401, {"ok": False, "error": "unauthorized — أضف ترويسة X-Eiko-Token"})

    def _not_found(self):
        self._reply(404, {"ok": False, "error": "not_found",
                          "hint": "المسارات: POST /wake-command /cancel /shutdown، GET /health /ping /status /config"})

    def _bad_request(self, msg):
        self._reply(400, {"ok": False, "error": msg})

    def _internal(self, where):
        import traceback
        LOG.error("استثناء غير معالج في %s:\n%s", where, traceback.format_exc())
        try:
            self._reply(500, {"ok": False, "error": "internal", "where": where})
        except Exception:
            pass

    # ---------- GET ----------

    def do_GET(self):
        try:
            path = self.path.split("?", 1)[0].rstrip("/")
            # فحص سريع بلا رمز — أول ما يجربه --doctor والمستخدم يدوياً
            if path in ("/health", "/ping"):
                if path == "/ping":
                    self._reply(200, {"ok": True, "pong": True,
                                      "pid": os.getpid(), "api": API_VERSION})
                else:
                    self._reply(200, self.server.health_snapshot())
                return
            if not self._authorized():
                self._unauthorized()
                return
            if path == "/status":
                st = dict(read_status())
                st["ok"] = True
                st["api"] = API_VERSION
                self._reply(200, st)
            elif path == "/config":
                self._reply(200, {"ok": True, "api": API_VERSION,
                                  "continuous_session": session_config()})
            else:
                self._not_found()
        except Exception:
            self._internal("do_GET " + self.path)

    # ---------- POST ----------

    def do_POST(self):
        try:
            path = self.path.split("?", 1)[0].rstrip("/")
            if not self._authorized():
                self._unauthorized()
                return
            if path not in ("/wake-command", "/cancel", "/shutdown"):
                # المسار القديم /command وغيره — 404 JSON صريح (لا فراغاً أبداً)
                self._not_found()
                return
            body = self._read_json_body()
            if isinstance(body, int):     # رمز خطأ 400 مضبوط مسبقاً
                return
            if path == "/cancel":
                cancel_mod.touch()
                LOG.info("إشارة إلغاء واردة من التطبيق (زر الإيقاف الطارئ)")
                self._reply(200, {"ok": True, "cancelled": True})
                return
            if path == "/shutdown":
                touch_stop()
                TERM_EVENT.set()
                LOG.info("طلب إيقاف كامل وارد من التطبيق — الوكيل يتوقف نظيفاً")
                self._reply(200, {"ok": True, "stopping": True})
                return
            self._handle_wake_command(body)
        except Exception:
            self._internal("do_POST " + self.path)

    def _read_json_body(self):
        """قراءة جسم الطلب والتحقق من حجمه وصلاحيته — يرجع dict أو int(400)"""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._bad_request("Content-Length غير صالح")
            return 400
        if length < 0 or length > MAX_BODY_BYTES:
            self._bad_request("body too large — الحد {} بايت".format(MAX_BODY_BYTES))
            return 400
        raw = self.rfile.read(length).decode("utf-8") if length else "{}"
        try:
            body = json.loads(raw or "{}")
        except Exception as e:
            self._bad_request("invalid json: {}".format(e))
            return 400
        if not isinstance(body, dict):
            self._bad_request("schema: الجسم يجب أن يكون JSON object مثل "
                              '{"text": "…"} أو {"audio_base64_wav": "…"}')
            return 400
        return body

    def _handle_wake_command(self, body):
        """
        المخطط الموحد (موثق في README):
          {"text": str?, "audio_base64_wav": str?, "await": bool?, "source": str?}
        القواعد:
          - أحدهما على الأقل text/audio_base64_wav وإلا 400 (مخطط ناقص).
          - نص إيقاف الجلسة («توقف»/«انتهيت»/stop) → إلغاء الأمر الجاري، لا تنفيذ.
          - نفس النص المتكرر ≥ anti_loop_max_similar → تجاهل (anti-loop).
          - await=true → الرد بعد انتهاء التنفيذ (بعد أن ينطق الوكيل النتيجة)
            حتى لا يسمع التطبيق نفسه؛ وإلا الرد فوري بـ queued.
        """
        text = body.get("text")
        audio_b64 = body.get("audio_base64_wav")
        await_mode = bool(body.get("await"))
        if text is not None and not isinstance(text, str):
            self._bad_request('schema: "text" يجب أن يكون نصاً مثل {"text": "افتح الكاميرا"}')
            return
        if audio_b64 is not None and not isinstance(audio_b64, str):
            self._bad_request('schema: "audio_base64_wav" يجب أن يكون نصاً (WAV مرمزاً base64)')
            return
        if not (str(text or "").strip() or str(audio_b64 or "").strip()):
            self._bad_request('schema: أرسل {"text": "أمرك"} أو {"audio_base64_wav": "…"} — أحدهما على الأقل')
            return

        # ١) عبارات إيقاف الجلسة — إلغاء فوري للأمر الجاري، بلا تنفيذ جديد
        if is_stop_phrase(text):
            cancel_mod.touch()
            LOG.info("عبارة إيقاف واردة (%r) — أُلغي الأمر الجاري وأُعلم التطبيق", text)
            self._reply(200, {"ok": True, "cancelled": True})
            return

        # ٢) فك الأمر الصوتي الوارد (M3) إن لم يكن هناك نص
        if not str(text or "").strip() and audio_b64:
            try:
                import base64 as _b64
                wav = os.path.join(paths.DATA_DIR, "command_in.wav")
                with open(wav, "wb") as f:
                    f.write(_b64.b64decode(audio_b64))
                import asr
                text, engine_used = asr.transcribe_file(wav)
                if text:
                    LOG.info("أمر صوتي وارد من التطبيق (%s): %s", engine_used, text)
                else:
                    LOG.warning("تعذر تفريغ الأمر الصوتي الوارد — لا محرك ملفات متاح "
                                "(ثبّت vosk أو whisper.cpp في Termux)")
            except Exception as e:
                LOG.error("فشل فك الأمر الصوتي الوارد: %s", e)
                self._bad_request("audio decode failed: {}".format(e))
                return

        text = str(text or "").strip()
        if not text:
            self._bad_request("empty text")
            return

        # ٣) anti-loop: نفس النص (المطبع) يكرر ≥ الحد → ضجيج أو التطبيق يسمع نفسه
        recent = getattr(self.server, "recent_texts", None)
        max_similar = int(session_config().get("anti_loop_max_similar", 3) or 3)
        if recent is not None:
            n = normalize(text)
            same = sum(1 for t in list(recent) if t == n)
            if same + 1 >= max_similar:
                LOG.warning("anti-loop: النص %r تكرر %d مرات — تجاهل (التطبيق يسمع نفسه أو ضجيج)",
                            text, same + 1)
                self._reply(200, {"ok": True, "ignored": True,
                                  "reason": "anti_loop", "repeated": same + 1})
                return
            recent.append(n)

        # ٤) التنفيذ: فوري (queued) أو بانتظار النتيجة (await)
        LOG.info("أمر وارد من التطبيق (await=%s): %s", await_mode, text)
        res = self.server.submit(text, await_mode)
        self._reply(200 if res.get("ok") else 500, res)

    def log_request(self, code="-", size="-"):
        """كل طلب يُسجَّل بسطر واحد (كان السجل مكتوماً تماماً من قبل)"""
        try:
            LOG.info("HTTP %s %s ← %s", self.command, self.path, code)
        except Exception:
            pass

    def log_message(self, fmt, *args):
        pass  # log_request يغطي التسجيل — نكتم ازدواج رسائل الخادم الخام


def make_server(on_command, port=0):
    """
    خادم الجسر على 127.0.0.1 فقط:
    - on_command(text) يُستدعى في خيط عامل واحد بالتسلسل (أمر واحد في اللحظة).
    - srv.submit(text, await_mode) يضع الأمر ويرد فوراً (queued) أو ينتظر
      انتهاء التنفيذ ويرد بنتيجته (await) — مع مهلة قصوى AWAIT_TIMEOUT_S.
    - srv.health_snapshot() لحالة فورية بلا رمز (لـ /health و --doctor).
    """
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), _CommandHandler)
    cmds = queue.Queue()
    counter = {"done": 0}
    worker_stop = threading.Event()
    srv.recent_texts = deque(maxlen=8)
    started_at = time.time()

    def _worker():
        while not worker_stop.is_set():
            try:
                item = cmds.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                summary = on_command(item["text"])
                item["result"] = {"ok": True,
                                  "summary": str(summary) if summary is not None else ""}
            except Exception as e:
                import traceback
                LOG.error("خطأ في تنفيذ أمر وارد:\n%s", traceback.format_exc())
                item["result"] = {"ok": False, "error": "execution failed: {}".format(e)}
            counter["done"] += 1
            item["event"].set()

    def _submit(text, await_mode=False):
        item = {"text": text, "event": threading.Event(), "result": None}
        cmds.put(item)
        if not await_mode:
            return {"ok": True, "queued": True}
        ok_wait = item["event"].wait(AWAIT_TIMEOUT_S)
        if not ok_wait:
            return {"ok": False, "error": "await timeout بعد {} ثانية (الأمر ما زال يعمل في الخلفية)".format(int(AWAIT_TIMEOUT_S))}
        return item["result"] or {"ok": False, "error": "no result"}

    def _health_snapshot():
        app_state = getattr(srv, "app_state", {})
        return {
            "ok": True,
            "running": True,
            "pid": os.getpid(),
            "port": srv.server_address[1],
            "api": API_VERSION,
            "uptime_s": int(time.time() - started_at),
            "commands_done": counter["done"],
            "app_connected": app_state.get("app_connected"),
            "battery_pct": app_state.get("battery_pct"),
            "voice_paused": app_state.get("voice_paused"),
            "session_enabled": bool(session_config().get("enabled", True)),
        }

    def _stop():
        worker_stop.set()
        try:
            srv.shutdown()
        except Exception:
            pass

    srv.submit = _submit
    srv.health_snapshot = _health_snapshot
    srv.stop = _stop
    srv.app_state = {}
    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    return srv


# ================= حلقة الوكيل الدائم =================

def run_daemon(on_command, port=8090, tick=30.0, status_extra=None):
    """
    حلقة الوكيل الدائم (M2):
    - خادم الأوامر في خيط + عامل واحد ينفذ الأوامر بالتسلسل.
    - نبضة كل tick: حالة/بطارية/اتصال التطبيق (فحص فعلي GET /ping بالرمز)
      في ملف الحالة — لا نعتمد على «نداء وارد» لتحديث الحالة.
    - يتوقف نظيفاً عند ملف التوقف أو SIGTERM (ومسار /shutdown الطارئ).
    """
    setup_logging()
    server = make_server(on_command, port=port)
    actual_port = server.server_address[1]

    # v2 — عمال الخلفية (استباقية/جدولة/نسيان/حلم) كلٌّ حسب features.*
    try:
        import workers
        workers.start_all(log=LOG.info)
    except Exception as e:
        LOG.info("عمال الخلفية: تعذر البدء: {}".format(e))

    write_status(running=True, pid=os.getpid(), port=actual_port,
                 started_at=time.time(), commands_done=0, battery_pct=None,
                 voice_paused=False, api=API_VERSION,
                 app_connected=False, **(status_extra or {}))
    clear_stop()

    battery_cache = None
    battery_at = 0.0
    stopped = False

    try:
        signal.signal(signal.SIGTERM, handle_sigterm)
    except Exception:
        pass

    LOG.info("الوكيل الدائم يعمل — الأوامر على 127.0.0.1:%d (POST /wake-command برمز الإقران)", actual_port)
    try:
        while not stopped:
            if stop_requested() or TERM_EVENT.is_set():
                stopped = True
                break
            # البطارية كل 5 دقائق (v2 12.3: تُسجَّل في performance.log)
            if time.time() - battery_at > 300:
                battery_cache = battery_pct()
                battery_at = time.time()
                try:
                    import performance
                    performance.log_battery(
                        battery_cache, charging=False,
                        voice_paused=voice_paused(battery_cache))
                except Exception:
                    pass
            # فحص فعلي كل tick (30 ثانية): هل التطبيق حياً على 8080؟
            app_ok = app_ping()
            server.app_state = {
                "app_connected": app_ok,
                "battery_pct": battery_cache,
                "voice_paused": voice_paused(battery_cache),
            }
            write_status(running=True, pid=os.getpid(), port=actual_port,
                         battery_pct=battery_cache,
                         voice_paused=voice_paused(battery_cache),
                         app_connected=app_ok,
                         commands_done=server.health_snapshot().get("commands_done", 0))
            time.sleep(tick)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
        clear_stop()
        write_status(running=False, pid=os.getpid(), stopped_at=time.time())
        LOG.info("أُوقف الوكيل الدائم.")
    return server.health_snapshot().get("commands_done", 0)


# ================= الميزة 5 — واجهة سطر الأوامر =================

def cli_start():
    """
    الميزة 5 — python daemon.py --start : بدء الوكيل الدائم من daemon.py
    مباشرة (نفس منطق eiko.py --daemon-start: إطلاق المشرف eiko-daemon.sh
    الذي يمسك termux-wake-lock والإشعار المثبت وإعادة التشغيل التلقائية).
    مصدر واحد للحقيقة: نستدعي دوال eiko — لا تكرار منطق.
    """
    import eiko  # استيراد مؤجل: يُحمَّل فقط عند طلب البدء من سطر الأوامر
    eiko.daemon_start()


def cli_stop():
    """الميزة 5 — python daemon.py --stop : إيقاف نظيف للوكيل والمشرف."""
    import eiko
    eiko.daemon_stop()


def cli_status():
    """الميزة 5 — python daemon.py --status : تقرير الحالة الكامل."""
    import eiko
    eiko.daemon_status_print()


def cli_main(argv=None):
    """الواجهة: python daemon.py [--start | --stop | --status]"""
    import argparse
    parser = argparse.ArgumentParser(
        description="إدارة وكيل إيكو الدائم (الميزة 5) — الاستماع المستمر لـ«يا إيكو»")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--start", action="store_true",
                       help="بدء الوكيل الدائم في الخلفية: قفل إيقاظ + إشعار + إعادة تشغيل تلقائية")
    group.add_argument("--stop", action="store_true",
                       help="إيقاف الوكيل الدائم نظيفاً")
    group.add_argument("--status", action="store_true",
                       help="تقرير الحالة: نبضات، بطارية، اتصال التطبيق، أوامر منفذة")
    args = parser.parse_args(argv)
    if not (args.start or args.stop or args.status):
        parser.print_help()
        return 0
    if args.start:
        cli_start()
    elif args.stop:
        cli_stop()
    else:
        cli_status()
    return 0


if __name__ == "__main__":
    cli_main()
