package com.eiko.app

import java.security.MessageDigest

/**
 * بوابة الرمز (الوحدة 0) — منطق مقارنة نقي قابل لاختبار الوحدات (JVM بلا أندرويد).
 *
 * يستخدمها ControlServer (عبر AuthToken) قبل توجيه أي مسار:
 * ترويسة X-Eiko-Token غائبة أو خاطئة → الطلب مرفوض (401).
 *
 * المقارنة بزمن ثابت (MessageDigest.isEqual) — لا مقارنة سلاسل مباشرة (==)
 * حتى لا تسرّب معلومات عن طول/محتوى الرمز عبر زمن الاستجابة.
 */
object TokenGate {

    /**
     * مطابقة الرمز المرسل مع الرمز المتوقع.
     * @param expected الرمز المتوقع (من SharedPreferences — يولَّد عند أول تشغيل)
     * @param provided ما وصل في ترويسة الطلب، أو null إن غابت الترويسة
     */
    fun matches(expected: String?, provided: String?): Boolean {
        if (expected.isNullOrBlank() || provided.isNullOrBlank()) return false
        return MessageDigest.isEqual(
            expected.toByteArray(Charsets.UTF_8),
            provided.toByteArray(Charsets.UTF_8)
        )
    }
}
