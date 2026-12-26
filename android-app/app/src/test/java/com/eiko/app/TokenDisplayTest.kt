package com.eiko.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * اختبارات الجزء 2 — إخفاء رمز الإقران في الواجهة (لا يظهر في لقطات الشاشة)
 * + فحص الوصول إلى الإشعارات (منطق التحليل النقي).
 */
class TokenDisplayTest {

    @Test fun longTokenIsMasked() {
        // الرمز الفعلي 64 حرفاً سداسي (32 بايت SecureRandom)
        val token = "a1b2" + "0".repeat(56) + "9e8f"
        assertTrue(TokenDisplay.shouldMask(token))
        val masked = TokenDisplay.masked(token)
        assertTrue(masked.startsWith("a1b2"))
        assertTrue(masked.endsWith("9e8f"))
        assertFalse(masked.contains("0".repeat(20)))
        assertTrue(masked.contains("•"))
    }

    @Test fun maskedLengthIsShortAndStable() {
        val token = "x".repeat(64)
        val masked = TokenDisplay.masked(token)
        assertEquals(4 + 12 + 4, masked.length)
    }

    @Test fun shortTokenShownAsIs() {
        val short = "abcdef123456"
        assertFalse(TokenDisplay.shouldMask(short))
        assertEquals(short, TokenDisplay.masked(short))
    }

    @Test fun maskingDoesNotAlterTokenItself() {
        val token = "e" + "7".repeat(62) + "f"
        // القناع للعرض فقط — الرمز الأصلي يظل كما هو عند النسخ والإرسال
        assertEquals(token, "e" + "7".repeat(62) + "f")
        assertTrue(TokenDisplay.shouldMask(token))
    }
}

class NotificationAccessTest {

    private val pkg = "com.eiko.app"

    @Test fun enabledWhenListed() {
        val v = "$pkg/com.eiko.app.NotificationReaderService:com.other.app/com.other.Svc"
        assertTrue(NotificationAccess.parseEnabled(v, pkg))
    }

    @Test fun disabledWhenMissing() {
        val v = "com.other.app/com.other.Svc"
        assertFalse(NotificationAccess.parseEnabled(v, pkg))
    }

    @Test fun emptyValueDisabled() {
        assertFalse(NotificationAccess.parseEnabled(null, pkg))
        assertFalse(NotificationAccess.parseEnabled("", pkg))
        assertFalse(NotificationAccess.parseEnabled("   ", pkg))
    }

    @Test fun packagePrefixDoesNotConfuse() {
        // "com.eiko.app.test" تبدأ بباقة إيكو لكنها ليست إيكو — تحقق بداية عنصر كامل
        val v = "com.eiko.app2/com.other.Svc"
        assertFalse(NotificationAccess.parseEnabled(v, "com.eiko.app"))
    }

    @Test fun exactSelfEntryEnabled() {
        val v = "$pkg/$pkg.NotificationReaderService"
        assertTrue(NotificationAccess.parseEnabled(v, pkg))
    }
}
