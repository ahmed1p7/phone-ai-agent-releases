package com.eiko.app

import java.io.File
import java.security.MessageDigest

/**
 * تحقق بصمة SHA-256 لملف التحديث (الوحدة 0) — منطق نقي قابل لاختبار الوحدات.
 *
 * القواعد (مطابقة لسلوك شاشة التحديث قبل فتح مثبت الحزم):
 *  1) غياب البصمة في البيان → رفض التثبيت (لا يُثبَّت ملف غير متحقَّق منه).
 *  2) البصمة قد تصل بصيغة "sha256:..." (حقل digest من GitHub) — يُقشر البادئة.
 *  3) المقارنة غير حساسة لحالة الأحرف (سداسي عشري).
 */
object UpdateVerify {

    /** حساب بصمة SHA-256 لملف (قراءة متدفقة 64KB — تعمل مع ملفات كبيرة) */
    fun sha256(file: File): String {
        val md = MessageDigest.getInstance("SHA-256")
        file.inputStream().use { ins ->
            val buf = ByteArray(64 * 1024)
            while (true) {
                val n = ins.read(buf)
                if (n < 0) break
                md.update(buf, 0, n)
            }
        }
        return md.digest().joinToString("") { "%02x".format(it) }
    }

    /** البصمة المتوقعة تطابق الفعلية؟ (بلا بصمة = رفض) */
    fun isMatch(expected: String?, actual: String): Boolean {
        if (expected.isNullOrBlank() || actual.isBlank()) return false
        return actual.equals(expected.removePrefix("sha256:").trim(), ignoreCase = true)
    }
}
