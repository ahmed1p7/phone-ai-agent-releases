package com.eiko.app

import android.content.Context
import java.security.SecureRandom

/**
 * رمز الإقران (الوحدة 0 — تحصين الأمان):
 * - يُولَّد مرة واحدة عند أول تشغيل (SecureRandom، 32 بايت = 64 حرفاً سداسي عشري)
 *   ويُخزَّن في SharedPreferences الخاصة بالتطبيق فقط.
 * - يُعرض في الشاشة الرئيسية لنسخه إلى Termux:
 *     python eiko.py --pair-token <الرمز>
 * - كل طلب إلى الخادم المحلي يجب أن يحمل الترويسة X-Eiko-Token بنفس الرمز،
 *   وإلا يُرفض بـ 401 — الخادم لا يقبل أي استثناء على ذلك.
 */
object AuthToken {

    /** اسم الترويسة التي يتوقعها الخادم في كل طلب */
    const val HEADER = "X-Eiko-Token"

    private const val PREFS = "eiko_security"
    private const val KEY = "control_token"
    private const val TOKEN_BYTES = 32

    /** الوحدة 1 — اسم ملف التفضيلات علني: مستمع خدمة كلمة التنبيه يراقبه لتجديد الرمز */
    const val PREFS_NAME = PREFS

    /** يرجع الرمز الحالي، ويولّده ويخزنه مرة واحدة عند أول طلب له */
    fun get(context: Context): String {
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        val existing = prefs.getString(KEY, null)
        if (existing != null && existing.length >= 32) return existing
        val token = generate()
        prefs.edit().putString(KEY, token).apply()
        return token
    }

    /** يولّد رمزاً عشوائياً جديداً (SecureRandom) بصيغة سداسية عشرية */
    fun generate(): String {
        val bytes = ByteArray(TOKEN_BYTES)
        SecureRandom().nextBytes(bytes)
        return joinHex(bytes)
    }

    /** مقارنة بزمن ثابت (منطق نقي في TokenGate — قابل لاختبار الوحدات) */
    fun matches(context: Context, provided: String?): Boolean =
        TokenGate.matches(get(context), provided)

    private fun joinHex(bytes: ByteArray): String {
        val sb = StringBuilder(bytes.size * 2)
        for (b in bytes) {
            val v = b.toInt() and 0xFF
            sb.append("0123456789abcdef"[v ushr 4])
            sb.append("0123456789abcdef"[v and 0x0F])
        }
        return sb.toString()
    }
}
