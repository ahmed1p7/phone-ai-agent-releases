# -*- coding: utf-8 -*-
"""
مخزن أسرار إيكو (الوحدة 0 — تحصين الأمان):
كل سر (رمز الإقران مع التطبيق، مفاتيح النماذج لاحقاً مثل AccessKey كلمة
التنبيه) يعيش في ملف واحد **خارج git**: ~/eiko/secrets.json —
أي بجانب المستودع لا داخله، ومدرج في .gitignore.

- لا يُطبع أي سر ولا يُكتب في السجلات أبداً.
- يمكن توجيه مسار الملف بمتغير البيئة EIKO_SECRETS_FILE (للاختبارات).
- الملف يُنشأ فقط عند أول كتابة (set_key) — القراءات الصامتة لا تلمس القرص.
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))

_ENV_FILE = os.environ.get("EIKO_SECRETS_FILE", "")

# الافتراضي: جذر المشروع ~/eiko/secrets.json — خارج مجلد المستودع المتتبع بـ git
DEFAULT_PATH = os.path.normpath(os.path.join(HERE, os.pardir, "secrets.json"))


def path():
    """مسار ملف الأسرار المستخدم فعلياً"""
    return _ENV_FILE or DEFAULT_PATH


def load():
    """قراءة الأسرار كقاموس — ملف غائب = قاموس فارغ (بلا أي كتابة على القرص)"""
    try:
        with open(path(), "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        # ملف تالف أو غير مقروء — نتعامل معه كأنه فارغ بدل تعطل الوكيل
        return {}


def get(key, default=None):
    """قراءة سر واحد"""
    return load().get(key, default)


def set_key(key, value):
    """
    كتابة سر واحد مع الحفاظ على بقية الأسرار.
    ينشئ الملف عند أول كتابة ويحاول قصر صلاحياته على صاحبه (600).
    """
    data = load()
    data[key] = value
    p = path()
    os.makedirs(os.path.dirname(p) or ".", exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass  # أنظمة لا تدعم chmod (مثل بعض بيئات الاختبار)
    return True


def get_control_token():
    """رمز الإقران مع تطبيق إيكو (يتطلب الترويسة X-Eiko-Token في كل طلب)"""
    return get("control_token")
