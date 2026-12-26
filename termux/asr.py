# -*- coding: utf-8 -*-
"""
محركات التعرف على الكلام في إيكو (M1):

    termux  : محرك الهاتف (termux-speech-to-text) — الافتراضي.
              يوجَّه للعربية عبر -l إن كان ثنائي termux-api يدعمه (نكتشف ذلك
              مرة واحدة ونخزن النتيجة، ويوجد تثبيت يدوي في config).
    vosk    : نموذج محلي offline — دقة عربية أفضل، يتطلب: pip install vosk
              + نموذج فوسك في /sdcard/Eiko/models/
    whisper : whisper.cpp — يدعم الجملة المختلطة عربي/إنجليزي (الميزة التي
              يعجز عنها محركا termux و vosk)، يتطلب بناءه في Termux.
    auto    : اختيار المحرك من آخر نتائج --asr-test — القياس يقرر لا التخمين.

قاعدة M1: كل غياب متطلب يُرجع سبباً واضحاً — لا انهيارات ولا صمت غامض.
كل الدوال النقية (بناء الوسائط، التهدئة، اختيار الأفضل، قراءة المخرجات)
قابلة لاختبار الوحدات بلا هاتف (انظر test_units.py).
"""
import json
import os
import re
import shutil
import subprocess
import time

import paths

# ---------------- الإعدادات ----------------

ASR_DEFAULTS = {
    "engine": "termux",              # termux | vosk | whisper | auto
    "language": "ar",                # ar / en / ar-SA ... (يُمرر للمحرك إن أمكن)
    "termux_language_args": None,    # مثال: ["-l", "ar"] — تثبيت يدوي يلغي الاكتشاف
    "vosk_model": "/sdcard/Eiko/models/vosk-ar-0.15",
    "whisper_model": "/sdcard/Eiko/models/ggml-base.bin",
    "cooldown_s": 1.2,               # M1: تهدئة بين نوافذ الاستماع (وقف وميض الميكروفون)
    "cooldown_max_s": 6.0,           # سقف التهدئة مهما طال الانتظار
}


def asr_config():
    """دمج إعدادات asr من config.json فوق الافتراضيات (بلا انهيار إن غاب المفتاح)"""
    merged = dict(ASR_DEFAULTS)
    try:
        from security import CONFIG
        user = CONFIG.get("asr")
        if isinstance(user, dict):
            merged.update(user)
    except Exception:
        pass
    return merged


# ---------------- توجيه لغة محرك termux ----------------

_FLAGS_CACHE = None  # في الذاكرة خلال التشغيل الواحد


def _flags_cache_path():
    return os.path.join(paths.DATA_DIR, ".stt_flags.json")


def build_language_args(language, language_flag_supported, pinned=None):
    """
    بناء وسائط اللغة لمحرك termux (دالة نقية — تُختبر بلا هاتف):
    - التثبيت اليدوي (pinned من config) له الأولوية دائماً.
    - ثم -l <language> إن كان الثنائي يدعمه.
    - لا شيء إن لم يدعمه — المحرك يستخدم لغة الجهاز.
    """
    if pinned:
        return list(pinned)
    if language and language_flag_supported:
        return ["-l", str(language)]
    return []


def probe_stt_flags(force=False, timeout=6):
    """
    اكتشاف دعم termux-speech-to-text لخيار اللغة (-l / --language) مرة واحدة.
    النتيجة تُخزن في مجلد البيانات (.stt_flags.json) حتى لا نعيد الاكتشاف.
    غياب الثنائي في هذه البيئة = غير مدعوم (لا ننفذ شيئاً).
    """
    global _FLAGS_CACHE
    if force:
        _FLAGS_CACHE = None
        try:
            os.remove(_flags_cache_path())
        except OSError:
            pass
    if _FLAGS_CACHE is not None:
        return _FLAGS_CACHE
    try:
        with open(_flags_cache_path(), "r", encoding="utf-8") as f:
            _FLAGS_CACHE = bool(json.load(f).get("language_flag", False))
            return _FLAGS_CACHE
    except Exception:
        pass
    cfg = asr_config()
    if cfg.get("termux_language_args"):
        # المستخدم ثبت الوسائط يدوياً — لا حاجة لأي اكتشاف
        _FLAGS_CACHE = True
        return True
    if not shutil.which("termux-speech-to-text"):
        _FLAGS_CACHE = False
        return False
    try:
        out = subprocess.run(
            ["termux-speech-to-text", "--help"],
            capture_output=True, text=True, timeout=timeout,
        )
        text = (out.stdout or "") + (out.stderr or "")
        supported = ("-l" in text) or ("--language" in text)
    except Exception:
        supported = False
    _FLAGS_CACHE = supported
    try:
        os.makedirs(paths.DATA_DIR, exist_ok=True)
        with open(_flags_cache_path(), "w", encoding="utf-8") as f:
            json.dump({"language_flag": supported}, f)
    except Exception:
        pass
    return supported


def termux_command(language=None):
    """أمر termux-speech-to-text النهائي بعد توجيه اللغة (اكتشاف أو تثبيت)"""
    cfg = asr_config()
    lang = language or cfg.get("language")
    extra = build_language_args(
        lang,
        probe_stt_flags(),
        cfg.get("termux_language_args"),
    )
    return ["termux-speech-to-text"] + extra


# ---------------- حلقة الاستماع المهذبة (M1) ----------------

def next_backoff(empty_windows, base=1.2, cap=6.0):
    """
    زمن التهدئة بعد n نافذة استماع فارغة متتالية.
    - 0 نافذة فارغة = لا انتظار (الكلام مسموع فوراً).
    - تزايد لطيف (×1.4) بسقف — يوقف «وميض الميكروفون» المتكرر الذي
      كان يسببه فتح نوافذ التعرف بلا توقف، ويظل يستجيب بسرعة عند أول كلام.
    """
    if empty_windows <= 0:
        return 0.0
    return float(min(base * (1.4 ** min(empty_windows, 12)), cap))


# ---------------- المحركات ----------------

class TermuxEngine(object):
    name = "termux"

    def available(self):
        if shutil.which("termux-speech-to-text"):
            return True, ""
        return False, "ثبّت تطبيق Termux:API من F-Droid ثم: pkg install termux-api"

    def transcribe(self, timeout=90, language=None, seconds=8):
        try:
            out = subprocess.run(
                termux_command(language),
                capture_output=True, text=True, timeout=timeout,
            )
            return (out.stdout or "").strip()
        except Exception:
            return ""


def record_wav(seconds, path, rate=16000, channels=1, wait_extra=6):
    """
    تسجيل مقطع WAV عبر termux-microphone-record (يستخدمه محركا vosk و whisper).
    يرجع True إن أنتج ملفاً غير فارغ.
    """
    if not shutil.which("termux-microphone-record"):
        return False
    try:
        subprocess.run(
            ["termux-microphone-record", "-d", str(int(seconds)), "-f", path,
             "-e", "wav", "-r", str(rate), "-c", str(channels)],
            capture_output=True, timeout=seconds + wait_extra,
        )
        return os.path.exists(path) and os.path.getsize(path) > 0
    except Exception:
        return False


class VoskEngine(object):
    name = "vosk"

    def available(self):
        try:
            import vosk  # noqa: F401
        except Exception:
            return False, "ثبّت vosk: pip install vosk"
        cfg = asr_config()
        m = cfg.get("vosk_model")
        if not m or not os.path.isdir(m):
            return False, "نموذج فوسك غير موجود في: {}".format(m)
        return True, ""

    def transcribe_file(self, wav_path, language=None):
        """تفريغ ملف WAV كاملاً بفوسك (M3 — الأوامر المسجلة من التطبيق)"""
        cfg = asr_config()
        try:
            import vosk
            import wave
            wf = wave.open(wav_path, "rb")
            rec = vosk.KaldiRecognizer(vosk.Model(cfg.get("vosk_model")), wf.getframerate())
            while True:
                data = wf.readframes(4000)
                if not data:
                    break
                rec.AcceptWaveform(data)
            result = json.loads(rec.FinalResult())
            return (result.get("text", "") or "").strip()
        except Exception:
            return ""

    def transcribe(self, timeout=90, language=None, seconds=8):
        wav = os.path.join(paths.DATA_DIR, "asr_vosk.wav")
        if not record_wav(seconds, wav):
            return ""
        try:
            return self.transcribe_file(wav, language=language)
        finally:
            try:
                os.remove(wav)
            except OSError:
                pass


WHISPER_BINS = ("whisper-cli", "whisper-cpp", "whisper", "main")


def whisper_binary():
    for b in WHISPER_BINS:
        p = shutil.which(b)
        if p:
            return p
    return None


def parse_whisper_output(text):
    """استخراج النص من مخرجات whisper.cpp (سطور [بداية → نهاية] النص) — دالة نقية"""
    lines = []
    for ln in (text or "").splitlines():
        m = re.search(r"\[[^\]]*\]\s*(.+)$", ln.strip())
        if m and m.group(1).strip():
            lines.append(m.group(1).strip())
    return " ".join(lines)


class WhisperEngine(object):
    name = "whisper"

    def available(self):
        if not whisper_binary():
            return False, "ابنِ whisper.cpp في Termux (انظر README — قسم الصوت)"
        cfg = asr_config()
        m = cfg.get("whisper_model")
        if not m or not os.path.exists(m):
            return False, "نموذج whisper غير موجود في: {}".format(m)
        return True, ""

    def transcribe_file(self, wav_path, language=None):
        """تفريغ ملف WAV بـ whisper.cpp (M3 — الأوامر المسجلة؛ يدعم المزج عربي/إنجليزي)"""
        cfg = asr_config()
        binary = whisper_binary()
        if not binary:
            return ""
        try:
            lang = language or cfg.get("language") or "auto"
            out = subprocess.run(
                [binary, "-m", cfg.get("whisper_model"), "-f", wav_path, "-l", str(lang), "-np"],
                capture_output=True, text=True, timeout=180,
            )
            return parse_whisper_output((out.stdout or "") + (out.stderr or ""))
        except Exception:
            return ""

    def transcribe(self, timeout=90, language=None, seconds=8):
        cfg = asr_config()
        binary = whisper_binary()
        if not binary:
            return ""
        wav = os.path.join(paths.DATA_DIR, "asr_whisper.wav")
        if not record_wav(seconds, wav):
            return ""
        try:
            lang = language or cfg.get("language") or "auto"
            out = subprocess.run(
                [binary, "-m", cfg.get("whisper_model"), "-f", wav, "-l", str(lang), "-np"],
                capture_output=True, text=True, timeout=max(timeout, seconds + 30),
            )
            return parse_whisper_output((out.stdout or "") + (out.stderr or ""))
        except Exception:
            return ""
        finally:
            try:
                os.remove(wav)
            except OSError:
                pass


_ENGINES = (TermuxEngine, VoskEngine, WhisperEngine)


def engines():
    return [cls() for cls in _ENGINES]


def engines_status():
    """[(الاسم، جاهز؟، السبب)] لكل محرك — لعرضها بـ --asr-status"""
    out = []
    for e in engines():
        ok, why = e.available()
        out.append((e.name, ok, why))
    return out


def resolve(name=None):
    """
    اختيار المحرك النهائي:
    - اسم صريح (termux|vosk|whisper) — أو من config، أو auto (من آخر قياس).
    - إن لم يكن متاحاً: نرجع محرك termux إن توفر، وإلا None مع السبب.
    يرجع (المحرك أو None، ملاحظة للعرض).
    """
    cfg = asr_config()
    wanted = (name or cfg.get("engine") or "termux").strip().lower()
    if wanted == "auto":
        best = pick_best(load_results())
        wanted = best if best else "termux"
    by_name = dict((e.name, e) for e in engines())
    eng = by_name.get(wanted)
    if eng is not None:
        ok, why = eng.available()
        if ok:
            note = "auto: من نتائج آخر قياس" if name == "auto" or cfg.get("engine") == "auto" else ""
            return eng, note
        # غير متاح → احتياط termux إن كان يعمل
        fallback = by_name.get("termux")
        if fallback is not None:
            ok2, why2 = fallback.available()
            if ok2:
                return fallback, "المطلوب «{}» غير متاح ({}). احتطنا بمحرك termux.".format(wanted, why)
    else:
        why = "محرك غير معروف: {}".format(wanted)
    return None, why


def transcribe_file(wav_path, language=None):
    """
    M3 — تفريغ ملف WAV كامل (الأوامر المسجلة من التطبيق):
    أول محرك ملفات متاح (vosk ثم whisper) — محرك termux لا يفك ملفات.
    يرجع (النص، اسم المحرك) أو ("", None) عند غياب المحركات.
    """
    for eng in engines():
        if eng.name == "termux":
            continue
        ok, _why = eng.available()
        if not ok:
            continue
        try:
            text = eng.transcribe_file(wav_path, language=language)
        except Exception:
            text = ""
        if text:
            return text, eng.name
    return "", None


# ---------------- قياس المحركات (--asr-test) ----------------

def _results_path():
    return os.path.join(paths.DATA_DIR, "asr_test.json")


def load_results():
    try:
        with open(_results_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_results(results):
    try:
        os.makedirs(paths.DATA_DIR, exist_ok=True)
        with open(_results_path(), "w", encoding="utf-8") as f:
            json.dump(results, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def pick_best(results):
    """
    أفضل محرك من نتائج القياس — دالة نقية:
    الدقة أولاً، وعند التعادل الأسرع. لا نتائج = None.
    """
    best, best_key = None, None
    for name, r in (results or {}).items():
        if not isinstance(r, dict) or int(r.get("n", 0)) <= 0:
            continue
        acc = float(r.get("accuracy", 0.0))
        lat = float(r.get("latency_ms", 0.0))
        key = (-acc, lat)
        if best_key is None or key < best_key:
            best, best_key = name, key
    return best


def score(transcribed, truth):
    """تشابه ما سمعه المحرك مع ما قلته فعلاً (بعد التطبيع العربي) — 0..1"""
    if not truth:
        return 0.0
    from matcher import normalize, similarity
    return similarity(normalize(transcribed or ""), normalize(truth))


def measure(engine, phrases, ask, on_record=None):
    """
    قياس محرك واحد على عبارات (ask=دالة تطلب من المستخدم النطق ثم ما قاله فعلاً).
    يرجع قاموس: n، accuracy، latency_ms. (اختبارات الوحدات تختبر اجتماعه في pick_best)
    """
    accs, lats = [], []
    for phrase in phrases:
        heard, ms = ask(engine, phrase)
        if ms is None:
            continue
        lats.append(ms)
        if heard is not None:
            accs.append(score(heard, phrase))
    n = len(accs)
    return {
        "n": n,
        "accuracy": round(sum(accs) / n, 3) if n else 0.0,
        "latency_ms": int(sum(lats) / len(lats)) if lats else 0,
    }
