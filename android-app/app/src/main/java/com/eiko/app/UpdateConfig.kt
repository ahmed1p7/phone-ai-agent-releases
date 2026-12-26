package com.eiko.app

/**
 * إعدادات قناة التحديث.
 *
 * القناة = مستودع عام صغير ينشر فيه كل إصدار جديد ملف الـ APK،
 * وبما أنه عام فإن أي هاتف يقدر يفحص آخر إصدار بدون أي توكن أو تسجيل دخول.
 *
 * مسار الفحص:
 *   1) البيان العام version.json (سريع + بدون حدود طلب)
 *   2) عند تعذّره: واجهة إصدارات GitHub (نفس القناة)
 */
object UpdateConfig {

    /** المستودع العام الذي تنزل فيه الإصدارات (قناة التحديث) */
    const val RELEASES_REPO = "ahmed1p7/phone-ai-agent-releases"

    /** البيان العام: رقم الإصدار + رابط ملف الـ APK */
    const val MANIFEST_URL = "https://raw.githubusercontent.com/$RELEASES_REPO/main/version.json"

    /** واجهة GitHub الرسمية: أحدث إصدار منشور (JSON) — بديل عند تعذّر البيان */
    const val LATEST_RELEASE_API = "https://api.github.com/repos/$RELEASES_REPO/releases/latest"

    /** اسم ملف البيان (version.json) داخل الإصدار */
    const val MANIFEST_ASSET = "version.json"

    /** GitHub يرفض الطلب بدون ترويسة User-Agent */
    const val USER_AGENT = "Eiko-Android-Updater"

    /** قناة الإشعارات */
    const val CHANNEL_ID = "eiko_updates"
    const val CHANNEL_NAME = "تحديثات إيكو"

    /** فحص دوري كل 6 ساعات افتراضياً — قابل للتغيير من شاشة الإعدادات (الجزء 1) */
    const val DEFAULT_INTERVAL_HOURS = 6L
    const val MIN_INTERVAL_HOURS = 1L    // WorkManager لا يقبل دوراً أقل من 15 دقيقة، وساعة حد معقول
    const val MAX_INTERVAL_HOURS = 72L

    /** مكان حفظ إعدادات التحديث (فاصل الفحص) */
    const val PREFS = "eiko_update_prefs"
    const val KEY_INTERVAL_HOURS = "update_interval_hours"

    /**
     * تقييد فاصل الفحص داخل الحدود المسموحة — دالة نقية (تُختبر بلا أندرويد):
     * قيمة سالبة/صفر/نص تالف من المستخدم لا تعطّل الفحص — تعود للحد الأدنى.
     */
    fun clampIntervalHours(hours: Long): Long =
        hours.coerceIn(MIN_INTERVAL_HOURS, MAX_INTERVAL_HOURS)

    /** اسم ملف الـ APK المنشور */
    fun apkFileName(versionName: String) = "eiko-$versionName.apk"
}
