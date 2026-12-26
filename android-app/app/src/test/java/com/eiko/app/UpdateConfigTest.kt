package com.eiko.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * اختبارات الجزء 1 — إعدادات قناة التحديث:
 * تقييد فاصل الفحص (قابل للضبط من الإعدادات) واسم ملف الـ APK المنشور.
 */
class UpdateConfigTest {

    @Test fun defaultIntervalIsSixHours() {
        assertEquals(6L, UpdateConfig.DEFAULT_INTERVAL_HOURS)
    }

    @Test fun clampIntervalAcceptsNormalValue() {
        assertEquals(6L, UpdateConfig.clampIntervalHours(6L))
        assertEquals(12L, UpdateConfig.clampIntervalHours(12L))
        assertEquals(1L, UpdateConfig.clampIntervalHours(1L))
        assertEquals(72L, UpdateConfig.clampIntervalHours(72L))
    }

    @Test fun clampIntervalFixesTooSmallValue() {
        assertEquals(1L, UpdateConfig.clampIntervalHours(0L))
        assertEquals(1L, UpdateConfig.clampIntervalHours(-5L))
    }

    @Test fun clampIntervalFixesTooLargeValue() {
        assertEquals(72L, UpdateConfig.clampIntervalHours(1000L))
    }

    @Test fun apkFileNameMatchesPublishedLinkFormat() {
        // CI ينشر eiko-<versionName>.apk ويبني الرابط على نفس الاسم
        assertEquals("eiko-2.2.42.apk", UpdateConfig.apkFileName("2.2.42"))
    }

    @Test fun manifestHasRequiredEndpoints() {
        // قناة التحديث ثابتة — التغيير هنا يكسر المحدّث في النسخ المثبتة
        assertEquals("ahmed1p7/phone-ai-agent-releases", UpdateConfig.RELEASES_REPO)
        assertTrue(UpdateConfig.MANIFEST_URL.endsWith("/version.json"))
        assertTrue(UpdateConfig.MANIFEST_URL.startsWith("https://raw.githubusercontent.com/"))
        assertTrue(UpdateConfig.LATEST_RELEASE_API.endsWith("/releases/latest"))
    }
}
