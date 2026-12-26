# -*- coding: utf-8 -*-
"""
v2 القسم 10.2 — الملفات: بحث/قراءة/كتابة داخل قائمة مجلدات مسموحة فقط
(allowlist من config: tools.file_allowlist — افتراضياً مجلدات التخزين العام).
"""
import os
import subprocess

from tools.base import Tool

_DEFAULT_DIRS = [
    "/sdcard/DCIM", "/sdcard/Download", "/sdcard/Documents",
    "/sdcard/Music", "/sdcard/Movies", "/sdcard/Pictures",
]


def _allowlist():
    try:
        import security
        cfg = (security.CONFIG.get("tools") or {}).get("file_allowlist")
        if cfg:
            return [str(d) for d in cfg]
    except Exception:
        pass
    return _DEFAULT_DIRS


def _inside(path, dirs):
    rp = os.path.realpath(path)
    for d in dirs:
        if rp.startswith(os.path.realpath(d) + os.sep) or rp == os.path.realpath(d):
            return True
    return False


def _unavailable_hint():
    return "البحث/القراءة داخل هذه المجلدات فقط: " + "، ".join(_allowlist())


class SearchFilesTool(Tool):
    name = "search_files"
    description = "البحث عن ملفات بالاسم داخل مجلدات مسموحة"
    parameters_schema = {"pattern": "جزء من اسم الملف", "limit": "اختياري"}

    def execute(self, args):
        pattern = str(args.get("pattern", "")).strip()
        if not pattern:
            return {"ok": False, "error": "search_files يحتاج pattern"}
        try:
            limit = max(1, min(int(args.get("limit", 20) or 20), 100))
        except (TypeError, ValueError):
            limit = 20
        found = []
        for d in _allowlist():
            if not os.path.isdir(d):
                continue
            try:
                p = subprocess.run(
                    ["find", d, "-iname", "*" + pattern + "*", "-type", "f"],
                    capture_output=True, text=True, timeout=25)
                lines = [l for l in (p.stdout or "").splitlines() if l.strip()]
                found.extend(lines[:limit])
            except Exception:
                continue
            if len(found) >= limit:
                break
        if not found:
            return {"ok": True, "detail": "لا نتائج لـ«{}». {}".format(pattern,
                        _unavailable_hint()), "results": []}
        shown = found[:limit]
        return {"ok": True, "detail": "وجدت {} ملفاً (أولها: {})".format(
            len(found), os.path.basename(shown[0])), "results": shown}


class ReadFileTool(Tool):
    name = "read_file"
    description = "قراءة ملف نصي من مجلد مسموح"
    parameters_schema = {"path": "مسار الملف"}

    def execute(self, args):
        path = str(args.get("path", "")).strip()
        if not path:
            return {"ok": False, "error": "read_file يحتاج path"}
        if not _inside(path, _allowlist()):
            return {"ok": False, "error": "خارج المجلدات المسموحة — " + _unavailable_hint()}
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read(20000)
            return {"ok": True, "detail": "قرأت {} ({} حرفاً)".format(
                os.path.basename(path), len(content)), "content": content}
        except FileNotFoundError:
            return {"ok": False, "error": "الملف غير موجود: " + path}
        except Exception as e:
            return {"ok": False, "error": "تعذرت القراءة: {}".format(e)}


class WriteFileTool(Tool):
    name = "write_file"
    description = "كتابة نص إلى ملف في مجلد مسموح (أداة حساسة)"
    parameters_schema = {"path": "مسار الملف", "content": "النص"}
    sensitive = True

    def execute(self, args):
        path = str(args.get("path", "")).strip()
        content = str(args.get("content", ""))
        if not path:
            return {"ok": False, "error": "write_file يحتاج path"}
        if not _inside(path, _allowlist()):
            return {"ok": False, "error": "خارج المجلدات المسموحة — " + _unavailable_hint()}
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
            return {"ok": True, "detail": "كُتب الملف: " + path}
        except Exception as e:
            return {"ok": False, "error": "تعذرت الكتابة: {}".format(e)}


def register(reg):
    reg.append(SearchFilesTool())
    reg.append(ReadFileTool())
    reg.append(WriteFileTool())
