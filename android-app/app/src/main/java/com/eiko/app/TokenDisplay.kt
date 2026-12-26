package com.eiko.app

/**
 * الجزء 2 — عرض رمز الإقران مخفياً افتراضياً (منطق نقي قابل لاختبار الوحدات):
 * لقطات الشاشة أو عيون الآخرين لا ترى الرمز كاملاً — نقرة واحدة تكشفه مؤقتاً.
 *
 * القاعدة: طول الرمز ≤ 12 حرفاً → يظهر كاملاً (لا يخفى القصير — لا فائدة أمنية)،
 * الأطول → أول 4 + نقاط + آخر 4 (الرمز الفعلي 64 حرفاً).
 */
object TokenDisplay {

    const val DOT = "•"

    /** الرمز مقنّع للعرض الافتراضي؟ (الطويل فقط يُقنَّع) */
    fun shouldMask(token: String): Boolean = token.length > 12

    /** صيغة العرض المقنَّع: أول 4 + نقاط + آخر 4 */
    fun masked(token: String): String {
        if (!shouldMask(token)) return token
        return token.take(4) + DOT.repeat(12) + token.takeLast(4)
    }
}
