# -*- coding: utf-8 -*-
"""
مسارات بيانات إيكو (الخطوة 8): كل البيانات تعيش في /sdcard/Eiko/ فقط:
  - tasks.db            (المهام المحفوظة والموثوقة)
  - trajectories.db     (مسارات التدريب)
  - logs/performance.log (زمن كل طبقة لكل مهمة)
  - screens/            (اللقطات المؤقتة)
  - models/             (النماذج المحلية gguf)

إن لم يكن /sdcard متاحاً (اختبارات بلا هاتف) نستخدم مجلداً محلياً بجانب الكود
حتى لا يتعطل أي شيء — لا يخرج أي ملف من مجلد إيكو أبداً.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

# إن أراد المستخدم تغيير مجلد البيانات يدوياً (للاختبارات):
_ENV_DIR = os.environ.get("EIKO_DATA_DIR", "")


def _from_config():
    """قراءة data_dir من config.json إن وُجد"""
    try:
        with open(os.path.join(HERE, "config.json"), "r", encoding="utf-8") as f:
            return json.load(f).get("data_dir", "/sdcard/Eiko")
    except Exception:
        return "/sdcard/Eiko"


def _writable(base):
    """هل يمكن الكتابة في هذا المجلد؟"""
    try:
        os.makedirs(base, exist_ok=True)
        probe = os.path.join(base, ".probe")
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return True
    except Exception:
        return False


def _resolve():
    if _ENV_DIR:
        return _ENV_DIR
    candidates = [_from_config(), "/sdcard/Eiko"]
    for base in candidates:
        if base and _writable(base):
            return base
    return os.path.join(HERE, "eiko_data")


DATA_DIR = _resolve()
LOGS_DIR = os.path.join(DATA_DIR, "logs")
SCREENS_DIR = os.path.join(DATA_DIR, "screens")
MODELS_DIR = os.path.join(DATA_DIR, "models")

TASKS_DB = os.path.join(DATA_DIR, "tasks.db")
TRAJECTORIES_DB = os.path.join(DATA_DIR, "trajectories.db")
PERF_LOG = os.path.join(LOGS_DIR, "performance.log")


def ensure_dirs():
    """إنشاء مجلدات البيانات عند أول تشغيل"""
    for d in (DATA_DIR, LOGS_DIR, SCREENS_DIR, MODELS_DIR):
        try:
            os.makedirs(d, exist_ok=True)
        except Exception:
            pass
