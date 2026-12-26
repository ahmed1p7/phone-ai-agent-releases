package com.eiko.app

/**
 * الجزء 2 — فحص الوصول إلى الإشعارات:
 * Android يخزن قائمة مستمعي الإشعارات المفعّلين في الإعدادات الآمنة
 * (enabled_notification_listeners) بصيغة "pkg/cls:pkg/cls".
 * المنطق هنا نقي قابل لاختبار الوحدات — القراءة الفعلية في enabled(context).
 */
object NotificationAccess {

    const val SECURE_KEY = "enabled_notification_listeners"

    /** هل باقة التطبيق ضمن مستمعي الإشعارات المفعّلين؟ — دالة نقية */
    fun parseEnabled(settingsValue: String?, packageName: String): Boolean {
        if (settingsValue.isNullOrBlank() || packageName.isBlank()) return false
        // الصيغة: "pkg/cls:pkg/cls" — نطابق «الباقة/» كاملة حتى لا تطابق
        // "com.eiko.app" باقة "com.eiko.app2" بأخطاء البادئة
        return settingsValue.split(":", ";")
            .map { it.trim() }
            .any { it.startsWith("$packageName/") }
    }

    /** الفحص الفعلي من إعدادات النظام */
    fun enabled(context: android.content.Context): Boolean {
        return try {
            val value = android.provider.Settings.Secure.getString(
                context.contentResolver, SECURE_KEY
            )
            parseEnabled(value, context.packageName)
        } catch (_: Exception) {
            false
        }
    }
}
