# -*- coding: utf-8 -*-
"""
الطبقة الصوتية لإيكو (الخطوة 7):
- الإدخال: termux-speech-to-text (محرك الهاتف — عربي).
- الإخراج: termux-tts-speak (نطق عربي).
- كلمة التنبيه: «يا إيكو» ثم الأمر — في وضع الاستماع.
- إشعار النتائج عبر termux-notification.

المتطلبات (مرة واحدة فقط):
1) تثبيت تطبيق «Termux:API» من F-Droid — من الرابط:
   https://f-droid.org/packages/com.termux.api/
2) تثبيت الحزمة داخل Termux:  pkg install termux-api
3) منح تطبيق Termux:API صلاحية الميكروفون عند أول استخدام.

M1 — توجيه اللغة والمحركات (انظر asr.py):
- يكتشف إيكو مرة واحدة إن كان termux-speech-to-text يدعم -l ثم يمرر
  لغة التعرف تلقائياً (افتراضياً العربية) — لم تعد بحاجة لتحويل لوحة
  المفاتيح إلى العربية قبل كل أمر صوتي (وإن لم يدعمه: جرّب --stt-probe
  وثبّت الوسائط يدوياً في config، أو استخدم محرك vosk/whisper).
"""
import re
import shutil
import subprocess
import time

import asr
from matcher.normalize import normalize

# كلمات التنبيه (تُقارن بعد التطبيع العربي — فتشمل يا إيكو/ايكو/إيكو)
WAKE_WORDS = ("يا ايكو", "يايكو", "ايكو", "يا echo", "echo")

# كلمات إنهاء جلسة الاستماع
STOP_WORDS = ("توقف", "خروج", "انهاء", "إيقاف", "ايقاف")


def _termux_api_available():
    return shutil.which("termux-speech-to-text") is not None


def listen_once(timeout=90, language=None):
    """
    نافذة استماع واحدة بالمحرك المضبوط في config (termux|vosk|whisper|auto).
    M1: توجيه اللغة — يمرر -l للمحرك إن كان يدعمه (اكتشاف مرة واحدة)،
    فتُعرَف «افتح الكاميرا» صحاً حتى لو كانت لوحة مفاتيح الجهاز إنجليزية.
    يرجع نصاً فارغاً عند الفشل أو الإلغاء.
    """
    engine, note = asr.resolve()
    if engine is None:
        print("تنبيه: لا محرك صوت متاح — " + (note or ""))
        print("ثبّت تطبيق Termux:API من F-Droid ثم: pkg install termux-api")
        return ""
    if note:
        print("الصوت: " + note)
    try:
        return (engine.transcribe(timeout=timeout, language=language) or "").strip()
    except subprocess.TimeoutExpired:
        return ""
    except Exception as e:
        print("تنبيه: فشل الاستماع: {}".format(e))
        return ""


def extract_command(text):
    """
    استخراج الأمر من جملة تبدأ بكلمة التنبيه «يا إيكو».
    يرجع نص الأمر (بلا كلمة التنبيه)، أو None إن لم تبدأ بها.
    """
    if not text:
        return None
    n = normalize(text)
    for wake in WAKE_WORDS:
        wn = normalize(wake)
        if n.startswith(wn):
            cmd = n[len(wn):].strip(" ،,:")
            # أعد النص الأصلي المتبقي قدر الإمكان: قص نفس عدد الحروف من الأصل
            return cmd or None
    return None


def listen_command(timeout=90):
    """
    وضع كلمة التنبيه: يستمع مرة واحدة ويعيد الأمر فقط إذا بدأ بـ «يا إيكو».
    يرجع نص الأمر أو None.
    """
    raw = listen_once(timeout=timeout)
    if not raw:
        return None
    return extract_command(raw)


def listen_loop(wake=True, handle_command=None, cooldown_base=None, cooldown_cap=None):
    """
    M1 — حلقة الاستماع المهذبة (البديل البنيوي عن while-True):
    - بعد كل نافذة فارغة تهدئة قصيرة تتزايد (سقف 6 ثوان) — فلا يعود
      الميكروفون «يومض» بفتح نوافذ التعرف المتتالي بلا توقف.
    - تُصفر التهدئة فور سماع أي كلام.
    - ترجع عند كلمة التوقف (توقف/خروج/إنهاء) أو إذا رجع handle_command القيمة False.
    يرجع عدد الأوامر المنفذة.
    """
    cfg = asr.asr_config()
    base = cooldown_base if cooldown_base is not None else float(cfg.get("cooldown_s", 1.2))
    cap = cooldown_cap if cooldown_cap is not None else float(cfg.get("cooldown_max_s", 6.0))
    handle_command = handle_command or (lambda text: None)
    empty = 0
    executed = 0
    while True:
        text = listen_command() if wake else (listen_once() or None)
        if text:
            empty = 0
            print("سمعت: " + text)
            if any(w in text for w in STOP_WORDS):
                return executed
            if handle_command(text) is False:
                return executed
            executed += 1
        else:
            empty += 1
            time.sleep(asr.next_backoff(empty, base=base, cap=cap))


def speak(text, language="ar"):
    """ينطق الجملة عبر محرك النطق في الهاتف"""
    if not text:
        return
    if not shutil.which("termux-tts-speak"):
        print("(لا يمكن النطق — pkg install termux-api) " + text)
        return
    try:
        subprocess.run(["termux-tts-speak", "-l", language, text], timeout=30)
    except Exception:
        # بعض المحركات لا تدعم تحديد اللغة — نحاول بدونها
        try:
            subprocess.run(["termux-tts-speak", text], timeout=30)
        except Exception:
            pass


def notify(text):
    """إشعار في شريط الإشعارات (مفيد في وضع الاستماع)"""
    if not shutil.which("termux-notification"):
        return
    try:
        subprocess.run(
            ["termux-notification", "--title", "إيكو", "--content", text],
            timeout=15,
        )
    except Exception:
        pass
