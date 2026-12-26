# -*- coding: utf-8 -*-
"""v2 القسم 10.2 — الوسائط: التحكم في المشغل وتشغيل ملف."""
from tools.base import Tool, phone_action

_MEDIA_OPS = ("play", "pause", "play_pause", "next", "previous", "stop")


class MediaControlTool(Tool):
    name = "media_control"
    description = "تحكم في المشغل الحالي: تشغيل/إيقاف/التالي/السابق"
    parameters_schema = {"op": "play|pause|next|previous|stop"}

    def execute(self, args):
        op = str(args.get("op", "")).lower()
        if op not in _MEDIA_OPS:
            return {"ok": False, "error": "op يجب أن تكون إحدى: " + "|".join(_MEDIA_OPS)}
        res = phone_action("media_control", {"op": op})
        if res.get("ok"):
            names = {"play": "تشغيل", "pause": "إيقاف مؤقت", "play_pause": "تشغيل/إيقاف",
                     "next": "التالي", "previous": "السابق", "stop": "إيقاف"}
            res["detail"] = "أُرسل أمر الوسائط: " + names.get(op, op)
        return res


class PlayMediaTool(Tool):
    name = "play_media"
    description = "تشغيل ملف صوت/فيديو من مسار معروف (اسم الملف أو مساره)"
    parameters_schema = {"path": "مسار الملف", "mime": "اختياري: audio/* أو video/*"}

    def execute(self, args):
        path = str(args.get("path", "")).strip()
        if not path:
            return {"ok": False, "error": "play_media يحتاج path"}
        res = phone_action("play_media", {"path": path,
                                          "mime": str(args.get("mime", ""))})
        if res.get("ok"):
            res["detail"] = "شُغّل: " + path
        return res


def register(reg):
    reg.append(MediaControlTool())
    reg.append(PlayMediaTool())
