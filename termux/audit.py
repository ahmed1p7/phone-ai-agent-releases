# -*- coding: utf-8 -*-
"""v2 القسم 13.4 — سجل التدقيق: كل استدعاء أداة حساسة في logs/audit.log
(من: eiko بالرمز، ماذا: الأداة والوسائط، متى، النتيجة)."""
import json
import os
import time

import paths

AUDIT_LOG = os.path.join(paths.LOGS_DIR, "audit.log")


def log(tool, args, ok, result=""):
    """سطر JSON واحد: {who, tool, args, ok, result, t} — لا يوقف العمل أبداً."""
    try:
        paths.ensure_dirs()
        with open(AUDIT_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps({
                "who": "eiko",
                "tool": str(tool),
                "args": args if isinstance(args, (dict, list)) else str(args),
                "ok": bool(ok),
                "result": str(result or "")[:300],
                "t": round(time.time(), 3),
            }, ensure_ascii=False) + "\n")
    except Exception:
        pass


def tail(limit=50):
    """آخر سطور السجل (للفحص والعرض)."""
    rows = []
    try:
        with open(AUDIT_LOG, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except FileNotFoundError:
        pass
    return rows[-int(limit):]
