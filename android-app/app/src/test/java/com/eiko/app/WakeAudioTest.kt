package com.eiko.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * اختبارات أدوات صوت كلمة التنبيه (M3) — منطق نقي بلا أندرويد:
 * بناء ملف WAV (ترويسة 44 بايت صحيحة) + قياس RMS لكشف السكون.
 */
class WakeAudioTest {

    @Test fun wavHeaderIsCanonical() {
        val pcm = ByteArray(3200) { it.toByte() }
        val wav = WakeAudio.buildWav(pcm)
        assertEquals(44 + pcm.size, wav.size)
        assertEquals("RIFF", String(wav, 0, 4, Charsets.US_ASCII))
        assertEquals("WAVE", String(wav, 8, 4, Charsets.US_ASCII))
        assertEquals("fmt ", String(wav, 12, 4, Charsets.US_ASCII))
        assertEquals("data", String(wav, 36, 4, Charsets.US_ASCII))
        // أحجام PCM 16-بت أحادي القناة بمعدل 16000
        assertEquals(36 + pcm.size, le32(wav, 4))
        assertEquals(1, le16(wav, 20))          // PCM
        assertEquals(1, le16(wav, 22))          // قناة واحدة
        assertEquals(16000, le32(wav, 24))      // المعدل
        assertEquals(2, le16(wav, 32))          // blockAlign
        assertEquals(16, le16(wav, 34))          // bits
        assertEquals(pcm.size, le32(wav, 40))   // حجم البيانات
        // البيانات نفسها بعد الترويسة
        assertTrue(wav.copyOfRange(44, 44 + 4).contentEquals(pcm.copyOfRange(0, 4)))
    }

    @Test fun emptyPcmStillValidWav() {
        val wav = WakeAudio.buildWav(ByteArray(0))
        assertEquals(44, wav.size)
        assertEquals(0, le32(wav, 40))
    }

    @Test fun rmsOfSilenceIsZero() {
        assertEquals(0.0, WakeAudio.rms16(ByteArray(64), 64), 0.0)
        assertEquals(0.0, WakeAudio.rms16(ByteArray(0), 0), 0.0)
    }

    @Test fun rmsOfConstantSignalEqualsAmplitude() {
        // إشارة ثابتة الجهد: الجهد الفعال = السعة نفسها
        val pcm = toPcm16(ShortArray(2048) { 1000 })
        assertEquals(1000.0, WakeAudio.rms16(pcm, pcm.size), 0.01)
        val negative = toPcm16(ShortArray(2048) { -1000 })
        assertEquals(1000.0, WakeAudio.rms16(negative, negative.size), 0.01)
    }

    @Test fun rmsIgnoresOddTrailingByte() {
        // بايت فردي زائد لا يُحسب عينة
        val pcm = toPcm16(ShortArray(10) { 500 })
        val withOdd = pcm + byteArrayOf(0x55)
        assertEquals(WakeAudio.rms16(pcm, pcm.size), WakeAudio.rms16(withOdd, withOdd.size), 0.0)
    }

    private fun le32(b: ByteArray, off: Int): Int =
        (b[off].toInt() and 0xff) or ((b[off + 1].toInt() and 0xff) shl 8) or
                ((b[off + 2].toInt() and 0xff) shl 16) or ((b[off + 3].toInt() and 0xff) shl 24)

    private fun le16(b: ByteArray, off: Int): Int =
        (b[off].toInt() and 0xff) or ((b[off + 1].toInt() and 0xff) shl 8)

    private fun toPcm16(samples: ShortArray): ByteArray {
        val out = ByteArray(samples.size * 2)
        for (i in samples.indices) {
            out[2 * i] = (samples[i].toInt() and 0xff).toByte()
            out[2 * i + 1] = ((samples[i].toInt() shr 8) and 0xff).toByte()
        }
        return out
    }
}
