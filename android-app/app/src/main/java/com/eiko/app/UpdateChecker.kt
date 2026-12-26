package com.eiko.app

import android.util.Log
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * فحص القناة عن إصدار أحدث من النسخة المثبتة.
 *
 * القناة عامة → الطلبات بدون توكن.
 * ترجع null إذا كان التطبيق على آخر إصدار (أو ما فيه إصدارات بعد).
 *
 * ترتيب المصادر:
 *  1) واجهة إصدارات GitHub — الأحدث دائماً (ملف raw على GitHub مخبّأ لعدة دقائق)
 *  2) البيان العام version.json — بديل إذا واجهت حد الطلبات أو انقطاع الشبكة
 */
object UpdateChecker {

    private const val TAG = "EikoUpdate"

    /** أقل فاصل بين عمليتي فحص تلقائيتين (يحمي حد طلبات GitHub غير المصادَق = 60/ساعة) */
    private const val THROTTLE_MS = 15L * 60L * 1000L

    @Volatile private var lastAttemptAt = 0L

    /**
     * يبدأ الفحص في خيط مستقل (لا يجمّد الواجهة).
     * @param force true = فحص إلزامي (زر المستخدم) يتجاوز الفاصل الزمني
     */
    fun check(force: Boolean = false, callback: (Result<UpdateInfo?>) -> Unit) {
        val now = System.currentTimeMillis()
        if (!force && now - lastAttemptAt < THROTTLE_MS) {
            Log.i(TAG, "فحص مؤجل — آخر فحص كان قبل أقل من 15 دقيقة")
            callback(Result.success(null))
            return
        }
        lastAttemptAt = now
        thread {
            try {
                callback(Result.success(fetchLatest()))
            } catch (e: Exception) {
                Log.w(TAG, "فشل فحص التحديث", e)
                callback(Result.failure(e))
            }
        }
    }

    /**
     * فحص متزامن للاستخدام من UpdateWorker (خيط خلفي كامل).
     * يرمي الاستثناء عند فشل الشبكة/حد الطلبات — Worker يقرر إعادة المحاولة.
     */
    fun checkNow(): UpdateInfo? = fetchLatest()

    private fun fetchLatest(): UpdateInfo? {
        // 1) واجهة الإصدارات — المصدر الأحدث
        var fromApi: UpdateInfo? = null
        try {
            fromApi = fromReleaseApi()
        } catch (e: Exception) {
            Log.w(TAG, "تعذّر الفحص عبر واجهة الإصدارات — سنجرب البيان", e)
        }
        if (fromApi != null) {
            Log.i(TAG, "تحديث متاح عبر واجهة الإصدارات: " + fromApi.versionName)
            return fromApi
        }

        // 2) البيان العام — بديل (قد يتأخر دقائق لأن GitHub يخبّئ هذا الملف)
        val manifest = try {
            getJson(UpdateConfig.MANIFEST_URL)
        } catch (e: Exception) {
            Log.w(TAG, "تعذّر قراءة البيان العام", e)
            null
        }
        if (manifest != null) {
            val info = fromManifest(manifest)
            if (info != null && info.versionCode > BuildConfig.VERSION_CODE) {
                Log.i(TAG, "تحديث متاح عبر البيان: " + info.versionName)
                return info
            }
        }

        Log.i(TAG, "لا يوجد تحديث (محلي=" + BuildConfig.VERSION_CODE + ")")
        return null
    }

    /** البيان العام: {versionCode, versionName, notes, apkUrl, apkSize, sha256} */
    private fun fromManifest(m: JSONObject): UpdateInfo? {
        val code = m.optInt("versionCode", 0)
        val url = m.optString("apkUrl", "")
        if (code <= 0 || url.isEmpty()) return null
        return UpdateInfo(
            versionName = m.optString("versionName", "").ifEmpty { code.toString() },
            versionCode = code,
            notes = m.optString("notes", "").trim(),
            apkUrl = url,
            apkSize = m.optLong("apkSize", m.optLong("size", 0L)),
            releaseUrl = m.optString("releaseUrl", ""),
            sha256 = m.optString("sha256", "").trim()
        )
    }

    /** واجهة الإصدارات: أحدث release + ملف APK بداخله */
    private fun fromReleaseApi(): UpdateInfo? {
        val release = getJson(UpdateConfig.LATEST_RELEASE_API) ?: return null

        // التاج يحمل رقم الإصدار الداخلي: v4
        val tag = release.optString("tag_name", "").trim()
        var versionCode = tag.removePrefix("v").trim().toIntOrNull() ?: 0
        var versionName = tag.removePrefix("v").trim()

        // البيان داخل الإصدار أدق من التاج
        var sha256 = ""
        manifestAsset(release)?.let { m ->
            if (m.optInt("versionCode", 0) > 0) versionCode = m.optInt("versionCode", versionCode)
            if (m.optString("versionName", "").isNotEmpty()) versionName = m.optString("versionName", versionName)
            sha256 = m.optString("sha256", "").trim()
        }

        var apkUrl = ""
        var apkSize = 0L
        val assets = release.optJSONArray("assets")
        if (assets != null) {
            for (i in 0 until assets.length()) {
                val a = assets.optJSONObject(i) ?: continue
                if (a.optString("name", "").endsWith(".apk", ignoreCase = true)) {
                    apkUrl = a.optString("browser_download_url", "")
                    apkSize = a.optLong("size", 0L)
                    // GitHub يوفر بصمة الملف نفسه في حقل digest: "sha256:..."
                    if (sha256.isEmpty()) {
                        sha256 = a.optString("digest", "")
                            .removePrefix("sha256:").trim()
                    }
                }
            }
        }
        if (apkUrl.isEmpty()) {
            Log.i(TAG, "الإصدار المنشور بدون ملف APK — لا يوجد تحديث")
            return null
        }

        if (versionCode <= BuildConfig.VERSION_CODE) {
            Log.i(TAG, "التطبيق محدث بالفعل (المحلي=" + BuildConfig.VERSION_CODE + " القناة=" + versionCode + ")")
            return null
        }

        return UpdateInfo(
            versionName = versionName.ifEmpty { versionCode.toString() },
            versionCode = versionCode,
            notes = release.optString("body", "").trim(),
            apkUrl = apkUrl,
            apkSize = apkSize,
            releaseUrl = release.optString("html_url", ""),
            sha256 = sha256
        )
    }

    /** يبحث عن asset باسم version.json ويحمله (منفصل عن رابط الـ APK) */
    private fun manifestAsset(release: JSONObject): JSONObject? {
        val assets = release.optJSONArray("assets") ?: return null
        for (i in 0 until assets.length()) {
            val a = assets.optJSONObject(i) ?: continue
            if (a.optString("name", "") == UpdateConfig.MANIFEST_ASSET) {
                val url = a.optString("browser_download_url", "")
                if (url.isEmpty()) return null
                return getJson(url)
            }
        }
        return null
    }

    /** طلب JSON بسيط مع ترويسة User-Agent (مطلوبة من GitHub) */
    private fun getJson(url: String): JSONObject? {
        var conn: HttpURLConnection? = null
        try {
            conn = (URL(url).openConnection() as HttpURLConnection).apply {
                requestMethod = "GET"
                connectTimeout = 12000
                readTimeout = 12000
                setRequestProperty("Accept", "application/vnd.github+json")
                setRequestProperty("User-Agent", UpdateConfig.USER_AGENT)
            }
            val code = conn.responseCode
            if (code == 404) return null          // ما فيه إصدارات بعد
            if (code == 403) throw IllegalStateException("تجاوز حد طلبات GitHub")
            if (code !in 200..299) throw IllegalStateException("HTTP $code من $url")
            val body = conn.inputStream.bufferedReader().use { it.readText() }
            return if (body.isBlank()) null else JSONObject(body)
        } finally {
            conn?.disconnect()
        }
    }
}
