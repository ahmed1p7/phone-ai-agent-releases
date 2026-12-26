package com.eiko.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.rules.TemporaryFolder
import org.junit.Test
import java.security.MessageDigest

/**
 * اختبارات بصمة SHA-256 (الوحدة 0) — نفس قواعد المثبت قبل فتح مثبت الحزم:
 * بلا بصمة → رفض؛ بصمة مطابقة (بلا حالة حساسة، مع بادئة sha256:) → قبول؛
 * بصمة مختلفة → رفض وحذف الملف.
 */
class UpdateVerifyTest {

    @get:Rule
    val tmp = TemporaryFolder()

    private fun expectedHash(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

    @Test fun sha256OfKnownContentMatches() {
        val f = tmp.newFile()
        f.writeBytes(byteArrayOf(1, 2, 3))
        assertEquals(expectedHash(byteArrayOf(1, 2, 3)), UpdateVerify.sha256(f))
    }

    @Test fun sha256OfEmptyFileMatches() {
        val f = tmp.newFile()
        f.writeBytes(ByteArray(0))
        assertEquals(expectedHash(ByteArray(0)), UpdateVerify.sha256(f))
    }

    @Test fun sha256OfLargerContentMatches() {
        val f = tmp.newFile()
        val data = ByteArray(200 * 1024) { (it % 251).toByte() }  // أكبر من مخزن القراءة 64KB
        f.writeBytes(data)
        assertEquals(expectedHash(data), UpdateVerify.sha256(f))
    }

    @Test fun correctHashAccepted() {
        val f = tmp.newFile()
        f.writeBytes(byteArrayOf(9))
        assertTrue(UpdateVerify.isMatch(UpdateVerify.sha256(f), UpdateVerify.sha256(f)))
    }

    @Test fun uppercaseExpectedAccepted() {
        val f = tmp.newFile()
        f.writeBytes(byteArrayOf(7))
        val actual = UpdateVerify.sha256(f)
        assertTrue(UpdateVerify.isMatch(actual.uppercase(), actual))
    }

    @Test fun shaPrefixStripped() {
        val f = tmp.newFile()
        f.writeBytes(byteArrayOf(5))
        val h = UpdateVerify.sha256(f)
        assertTrue(UpdateVerify.isMatch("sha256:$h", h))
    }

    @Test fun missingHashRefuses() {
        val f = tmp.newFile()
        f.writeBytes(byteArrayOf(2))
        assertFalse(UpdateVerify.isMatch(null, UpdateVerify.sha256(f)))
        assertFalse(UpdateVerify.isMatch("", UpdateVerify.sha256(f)))
        assertFalse(UpdateVerify.isMatch("   ", UpdateVerify.sha256(f)))
    }

    @Test fun tamperedHashRefuses() {
        val f = tmp.newFile()
        f.writeBytes(byteArrayOf(3))
        val wrong = expectedHash(byteArrayOf(4))  // بصمة محتوى آخر
        assertFalse(UpdateVerify.isMatch(wrong, UpdateVerify.sha256(f)))
    }
}
