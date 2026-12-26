package com.eiko.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * اختبارات بوابة الرمز (الوحدة 0) — نفس قواعد الـ 401/200 في الخادم:
 * بلا ترويسة أو برمز خطأ → رفض؛ بالرمز الصحيح فقط → قبول.
 */
class TokenGateTest {

    /** رمز إقران بشكله الحقيقي: 64 حرفاً سداسياً عشرياً */
    private val token = "f".repeat(64)

    @Test fun missingHeaderRejected() = assertFalse(TokenGate.matches(token, null))

    @Test fun emptyHeaderRejected() = assertFalse(TokenGate.matches(token, ""))

    @Test fun blankHeaderRejected() = assertFalse(TokenGate.matches(token, "   "))

    @Test fun wrongTokenRejected() = assertFalse(TokenGate.matches(token, "deadbeef"))

    @Test fun prefixOfTokenRejected() =
        assertFalse(TokenGate.matches(token, token.substring(0, 32)))

    @Test fun suffixOfTokenRejected() =
        assertFalse(TokenGate.matches(token, token.substring(32)))

    @Test fun correctTokenAccepted() = assertTrue(TokenGate.matches(token, token))

    @Test fun noExpectedTokenRejected() {
        // لا يوجد رمز متوقع أصلاً → كل الطلبات مرفوضة (أأمن من القبول الدائم)
        assertFalse(TokenGate.matches(null, token))
        assertFalse(TokenGate.matches("", token))
    }

    @Test fun generatedTokenIs64LowercaseHex() {
        val t = AuthToken.generate()
        assertEquals(64, t.length)
        assertTrue("يجب أن يكون سداسياً عشرياً صغيراً: $t", t.matches(Regex("^[0-9a-f]{64}$")))
    }

    @Test fun generationIsRandom() {
        // SecureRandom حقيقي — توليد مرتين لا يعطي نفس الرمز
        assertFalse(AuthToken.generate() == AuthToken.generate())
    }
}
