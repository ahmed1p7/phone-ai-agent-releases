package com.eiko.app

import fi.iki.elonen.NanoHTTPD
import org.json.JSONArray
import org.json.JSONObject
import java.util.HashMap

/**
 * خادم HTTP المحلي (NanoHTTPD) في إيكو — مستقبل أوامر وكيل بايثون من Termux.
 * مسارات:
 *   GET  /ping            → حالة الخدمة (+ هل الرؤية جاهزة)
 *   GET  /screen          → شجرة عناصر الشاشة: ui_tree + active_package + activity
 *                           (+ screenshot_base64 فقط إذا طُلب: /screen?screenshot=1)
 *   GET  /screenshot      → لقطة الشاشة JPEG base64 (المصدر: MediaProjection،
 *                           والاحتياط: إمكانية الوصول) مع حجب حقول كلمات المرور
 *                           /screenshot?mask=1 (الحجب مفعّل افتراضياً)
 *   GET  /apps            → قائمة التطبيقات
 *   GET  /logs            → آخر سجلات العمليات
 *   POST /action          → تنفيذ إجراء، الجسم: {"action":"tap","args":{"x":1,"y":2}}
 * مقيد بـ 127.0.0.1 فقط — لا يستقبل اتصالات خارجية، ولا يطلب الإنترنت إطلاقاً.
 *
 * الوحدة 0 — المصادقة: كل مسار (بلا أي استثناء) يتطلب ترويسة X-Eiko-Token
 * مطابقة لرمز الإقران المعروض في شاشة التطبيق. غيابها أو خطؤها → 401.
 */
class ControlServer(private val service: DeviceControlService) :
    NanoHTTPD("127.0.0.1", DeviceControlService.PORT) {

    override fun serve(session: NanoHTTPD.IHTTPSession): NanoHTTPD.Response {
        return try {
            // بوابة المصادقة — قبل أي توجيه لأي مسار
            if (!authorized(session)) {
                DeviceControlService.log("رفض طلب بلا رمز إقران صحيح (${session.method} ${session.uri})")
                return status(401, "غير مصرح — أضف ترويسة X-Eiko-Token برمز الإقران المعروض في شاشة تطبيق إيكو")
            }
            val uri = session.uri.trim().trimEnd('/').ifEmpty { "/" }
            when (session.method) {
                NanoHTTPD.Method.GET -> when (uri) {
                    "/", "/ping" -> json(ping())
                    "/screen" -> json(screenWithOptionalScreenshot(session))
                    "/screenshot" -> json(screenshot(session))
                    "/apps" -> json(service.appsJson())
                    "/logs" -> json(logs())
                    "/wake" -> json(WakeWordService.statusJson(service))
                    "/notifications" -> json(notifications(session))
                    // الجزء 4 — جهات الاتصال للوكيل: ?query=نص&limit=30 (يحتاج READ_CONTACTS ممنوحة)
                    "/contacts" -> json(contacts(session))
                    else -> status(404, "مسار غير معروف: $uri")
                }
                NanoHTTPD.Method.POST -> when (uri) {
                    "/action" -> handleAction(session)
                    "/wake" -> handleWake(session)
                    else -> status(404, "مسار غير معروف: $uri")
                }
                else -> status(405, "طريقة غير مدعومة")
            }
        } catch (e: Exception) {
            status(500, "خطأ داخلي في الخادم: ${e.message}")
        }
    }

    /** قراءة قيمة باراميتر من الطلب (مثل: /screenshot?mask=1) */
    private fun param(session: NanoHTTPD.IHTTPSession, name: String): String? {
        return try {
            session.parameters[name]?.firstOrNull()
        } catch (_: Exception) {
            null
        }
    }

    /**
     * بوابة المصادقة (الوحدة 0): ترويسة X-Eiko-Token موجودة ومطابقة لرمز الإقران.
     * البحث عن الترويسة غير حساس لحالة الأحرف — برامج العملاء المختلفة ترسلها
     * بأشكال مختلفة (X-Eiko-Token / x-eiko-token).
     * المقارنة بزمن ثابت (MessageDigest.isEqual) لا بمقارنة سلسلة مباشرة.
     */
    private fun authorized(session: NanoHTTPD.IHTTPSession): Boolean {
        val provided = try {
            session.headers.entries
                .firstOrNull { it.key.equals(AuthToken.HEADER, ignoreCase = true) }
                ?.value
        } catch (_: Exception) {
            null
        }
        return AuthToken.matches(service, provided)
    }

    /**
     * /screen — المصدر الأساسي للمعلومات (قاعدة السرعة):
     * شجرة العناصر دائماً، والصورة فقط إذا طلبها الوكيل صراحة (?screenshot=1)
     * بعد استنفاد خيارات الشجرة — وتكون محجوبة الحساس.
     */
    private fun screenWithOptionalScreenshot(session: NanoHTTPD.IHTTPSession): JSONObject {
        val base = service.buildScreenJson()
        val wantShot = param(session, "screenshot") == "1"
        if (wantShot && base.optBoolean("ok", false)) {
            val shot = screenshot(session)
            if (shot.optBoolean("ok", false)) {
                base.put("screenshot_base64", shot.optString("image_base64_jpeg"))
                base.put("screenshot_masked", shot.optBoolean("masked", true))
                base.put("screenshot_source", shot.optString("source", ""))
            } else {
                base.put("screenshot_error", shot.optString("error", "تعذر التقاط الصورة"))
            }
        }
        return base
    }

    /**
     * /screenshot — لقطة الشاشة (الخطوة 2):
     * 1) المصدر الأول: ScreenCaptureService (MediaProjection) إن كانت جاهزة.
     * 2) الاحتياط: لقطة إمكانية الوصول (API 30+).
     * حجب حقول كلمات المرور مفعّل افتراضياً (?mask=1) — قاعدة السرعة رقم 3.
     */
    private fun screenshot(session: NanoHTTPD.IHTTPSession): JSONObject {
        val mask = (param(session, "mask") ?: "1") != "0"
        val maskRects = if (mask) service.passwordRects() else emptyList()

        val mediaShot = ScreenCaptureService.current?.captureBlocking(maskRects)
        if (mediaShot != null && mediaShot.optBoolean("ok", false)) {
            return mediaShot.put("source", "mediaprojection")
        }

        // الاحتياط عبر إمكانية الوصول — بنفس حجب الحساس
        val fallback = service.doAction("screenshot", JSONObject().put("mask", mask))
        if (fallback.optBoolean("ok", false)) {
            return fallback.put("source", "accessibility")
        }
        val reason = mediaShot?.optString("error") ?: fallback.optString("error")
        return JSONObject().put("ok", false).put("error", reason)
    }

    private fun handleAction(session: NanoHTTPD.IHTTPSession): NanoHTTPD.Response {
        val files = HashMap<String, String>()
        try {
            session.parseBody(files)
        } catch (e: Exception) {
            return status(400, "تعذر قراءة جسم الطلب: ${e.message}")
        }
        val raw = files["postData"] ?: ""
        if (raw.isBlank()) {
            return status(400, "جسم الطلب فارغ — أرسل JSON مثل: {\"action\":\"home\",\"args\":{}}")
        }
        return try {
            val body = JSONObject(raw)
            val action = body.optString("action")
            val args = body.optJSONObject("args") ?: JSONObject()
            if (action.isBlank()) {
                status(400, "الحقل action مطلوب")
            } else {
                val result = service.doAction(action, args)
                if (result.optBoolean("ok", false)) {
                    DeviceControlService.log("نجح: $action — ${result.optString("detail", "")}")
                } else {
                    DeviceControlService.log("فشل: $action — ${result.optString("error", "")}")
                }
                json(result)
            }
        } catch (e: org.json.JSONException) {
            status(400, "JSON غير صالح: ${e.message}")
        }
    }

    private fun ping(): JSONObject {
        return JSONObject()
            .put("ok", true)
            .put("service", DeviceControlService.connected)
            .put("current_app", DeviceControlService.currentPackage)
            .put("screen_capture", ScreenCaptureService.active)
            .put("wake", WakeWordService.active)
    }

    /**
     * M3 — POST /wake {"action":"enable"|"disable"|"calibrate"}
     * enable: يبدأ خدمة كلمة التنبيه (قد يرفض النظام البدء من الخلفية — الرسالة توضح)
     * calibrate: يضبط حد السكون من أرضية الضجيج المحيط
     */
    private fun handleWake(session: NanoHTTPD.IHTTPSession): NanoHTTPD.Response {
        val files = HashMap<String, String>()
        try {
            session.parseBody(files)
        } catch (e: Exception) {
            return status(400, "تعذر قراءة جسم الطلب: ${e.message}")
        }
        val action = try {
            JSONObject(files["postData"] ?: "").optString("action", "")
        } catch (e: org.json.JSONException) {
            ""
        }
        return when (action) {
            "enable" -> {
                // إصلاح انهيار أندرويد 14: بلا صلاحية الميكروفون لا نبدأ خدمة
                // نوع microphone إطلاقاً (كانت ترمي SecurityException) — نرجع سبباً واضحاً
                if (!WakeAudioPermission.granted(service)) {
                    json(JSONObject().put("ok", false)
                        .put("error", "صلاحية الميكروفون غير ممنوحة — افتح تطبيق إيكو واضغط زر التفعيل لطلب الإذن"))
                } else try {
                    WakeWordService.setEnabled(service, true)
                    WakeWordService.requestStart(service)
                    DeviceControlService.log("كلمة التنبيه: طُلب التفعيل من الوكيل")
                    json(JSONObject().put("ok", true).put("action", "enable"))
                } catch (e: Exception) {
                    json(JSONObject().put("ok", false)
                        .put("error", "رفض النظام بدء خدمة الميكروفون من الخلفية — افتح تطبيق إيكو واضغط زر التفعيل"))
                }
            }
            "disable" -> {
                WakeWordService.requestStop(service)
                DeviceControlService.log("كلمة التنبيه: طُلب الإيقاف من الوكيل")
                json(JSONObject().put("ok", true).put("action", "disable"))
            }
            "calibrate" -> {
                val srv = WakeWordService.current
                if (srv == null) {
                    json(JSONObject().put("ok", false).put("error", "خدمة كلمة التنبيه غير مشغّلة"))
                } else {
                    json(srv.calibrate())
                }
            }
            else -> status(400, "action يجب أن تكون enable أو disable أو calibrate")
        }
    }

    private fun logs(): JSONObject {
        return JSONObject()
            .put("ok", true)
            .put("logs", JSONArray(DeviceControlService.getLogs()))
    }

    /**
     * M7E — GET /notifications?limit=10 : آخر الإشعارات من قارئ الإشعارات
     * (ذاكرة فقط، بلا أي كتابة قرص). إن لم يفعّل المستخدم قارئ الإشعارات
     * من إعدادات النظام يرجع connected=false مع إرشاد التفعيل.
     */
    private fun notifications(session: NanoHTTPD.IHTTPSession): JSONObject {
        val limit = try {
            (param(session, "limit") ?: "10").toInt()
        } catch (_: Exception) {
            10
        }
        val base = NotificationReaderService.statusJson()
        if (!NotificationReaderService.connected) {
            return base.put("ok", false)
                .put("error", "قارئ الإشعارات غير مفعّل — الإعدادات ← تطبيقات خاصة " +
                     "← الوصول إلى الإشعارات ← إيكو ← تشغيل")
        }
        return base.put("ok", true)
            .put("notifications", NotificationReaderService.latest(limit))
    }

    /**
     * الجزء 4 — GET /contacts?query=نص&limit=30 : جهات الاتصال من المزوّد
     * (يحتاج صلاحية READ_CONTACTS التي يطلبها المستخدم من الواجهة).
     * يمر عبر بوابة الرمز مثل كل المسارات — والأسماء لا تخرج من الهاتف.
     */
    private fun contacts(session: NanoHTTPD.IHTTPSession): JSONObject {
        val query = param(session, "query") ?: ""
        val limit = try {
            (param(session, "limit") ?: "30").toInt()
        } catch (_: Exception) {
            30
        }
        return ContactsProvider.endpointJson(service, query, limit)
    }

    private fun json(o: JSONObject): NanoHTTPD.Response {
        return newFixedLengthResponse(
            NanoHTTPD.Response.Status.OK,
            "application/json; charset=utf-8",
            o.toString()
        )
    }

    private fun status(code: Int, msg: String): NanoHTTPD.Response {
        val st = NanoHTTPD.Response.Status.lookup(code)
            ?: NanoHTTPD.Response.Status.INTERNAL_ERROR
        return newFixedLengthResponse(
            st,
            "application/json; charset=utf-8",
            JSONObject().put("ok", false).put("error", msg).toString()
        )
    }
}
