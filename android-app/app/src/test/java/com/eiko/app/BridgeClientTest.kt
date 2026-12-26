package com.eiko.app

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * اختبارات الوحدة 1 — إصلاح جذر «سمع كلمة التنبيه لكن الوكيل غير متصل»:
 * التصنيف والجدولة وآلة حالة التسليم والرمز الطازج — كلها نقية بلا شبكة
 * (نفس أسلوب بوابة الرمز في TokenGateTest: المنطق مستخرج ليُختبر وحده).
 */
class BridgeClientTest {

    // ---------- الجدولة (المواصفة: 500ms → 1s → 2s ثم دورة كل 3 ثوان حتى 30 ثانية) ----------

    @Test fun healthBackoffMatchesSpec() =
        assertArrayEquals(longArrayOf(500, 1000, 2000), BridgeClient.HEALTH_BACKOFF_MS)

    @Test fun commandWindowIsTenCycles() =
        assertEquals(10, BridgeClient.commandMaxAttempts())

    @Test fun endpointsAreLoopback8090UnifiedPath() {
        // حماية من تراجع H3 (منفذ/مسار خاطئ): الصحة واللأمر على 8090 فقط
        assertTrue(BridgeClient.HEALTH_URL.startsWith("http://127.0.0.1:8090/"))
        assertTrue(BridgeClient.HEALTH_URL.endsWith("/health"))
        assertTrue(BridgeClient.COMMAND_URL.startsWith("http://127.0.0.1:8090/"))
        assertTrue(BridgeClient.COMMAND_URL.endsWith("/wake-command"))
    }

    // ---------- التصنيف: لكل فشل صنف وسبب مختلف (لا «غير متصل» عامة) ----------

    @Test fun connectionFailureIsDead() =
        assertEquals(BridgeClient.Outcome.Dead, BridgeClient.classify(null))

    @Test fun acceptedIs200() =
        assertEquals(BridgeClient.Outcome.Accepted, BridgeClient.classify(200))

    @Test fun unauthorizedIs401() =
        assertEquals(BridgeClient.Outcome.Unauthorized, BridgeClient.classify(401))

    @Test fun oldDaemonIs404() =
        assertEquals(BridgeClient.Outcome.OldDaemon, BridgeClient.classify(404))

    @Test fun serverErrorKeepsItsCode() =
        assertEquals(BridgeClient.Outcome.HttpError(500), BridgeClient.classify(500))

    // ---------- آلة حالة التسليم ----------

    @Test fun deadDaemonRetriedExactlyTenCyclesThenAborts() {
        val m = BridgeClient.Delivery()
        var cycles = 0
        while (m.beginCycle()) {
            cycles++
            val action = m.afterPost(BridgeClient.Outcome.Dead)
            if (cycles < 10)
                assertTrue(action is BridgeClient.Delivery.Action.WaitAndPost)
            else
                assertTrue(action is BridgeClient.Delivery.Action.Abort)
        }
        assertEquals(10, cycles)
    }

    @Test fun oldDaemonAbortsImmediatelyWithItsOutcome() {
        // جذر الخلل المعروف: وكيل قديم يرد 404 — لا فائدة من 30 ثانية إعادة
        val m = BridgeClient.Delivery()
        assertTrue(m.beginCycle())
        val action = m.afterPost(BridgeClient.Outcome.OldDaemon)
        assertTrue(action is BridgeClient.Delivery.Action.Abort)
        assertEquals(BridgeClient.Outcome.OldDaemon,
            (action as BridgeClient.Delivery.Action.Abort).outcome)
    }

    @Test fun unauthorizedRetriesOnceWithFreshTokenThenAborts() {
        val m = BridgeClient.Delivery()
        assertTrue(m.beginCycle())
        assertTrue(m.afterPost(BridgeClient.Outcome.Unauthorized)
            is BridgeClient.Delivery.Action.RetryNowWithFreshToken)
        val second = m.afterPost(BridgeClient.Outcome.Unauthorized)
        assertTrue(second is BridgeClient.Delivery.Action.Abort)
        assertEquals(BridgeClient.Outcome.Unauthorized,
            (second as BridgeClient.Delivery.Action.Abort).outcome)
    }

    @Test fun freshTokenRetryCanSucceed() {
        // رمزٌ جُدِّد بين الطلبين: المحاولة الفورية الثانية بالرمز الجديد تنجح
        val m = BridgeClient.Delivery()
        m.beginCycle()
        assertTrue(m.afterPost(BridgeClient.Outcome.Unauthorized)
            is BridgeClient.Delivery.Action.RetryNowWithFreshToken)
        assertTrue(m.afterPost(BridgeClient.Outcome.Accepted)
            is BridgeClient.Delivery.Action.Delivered)
    }

    @Test fun daemonRevivesMidWindowAndDelivers() {
        // الوكيل قُتل ثم أُحيا خلال نافذة الـ30 ثانية → الأمر يصل في النهاية
        val m = BridgeClient.Delivery()
        m.beginCycle()
        assertTrue(m.afterPost(BridgeClient.Outcome.Dead) is BridgeClient.Delivery.Action.WaitAndPost)
        m.beginCycle()
        assertTrue(m.afterPost(BridgeClient.Outcome.Dead) is BridgeClient.Delivery.Action.WaitAndPost)
        m.beginCycle()
        assertTrue(m.afterPost(BridgeClient.Outcome.Accepted) is BridgeClient.Delivery.Action.Delivered)
    }

    @Test fun serverError5xxRetriedButClientError4xxAborts() {
        val m5 = BridgeClient.Delivery()
        m5.beginCycle()
        assertTrue(m5.afterPost(BridgeClient.Outcome.HttpError(502)) is BridgeClient.Delivery.Action.WaitAndPost)
        val m4 = BridgeClient.Delivery()
        m4.beginCycle()
        assertTrue(m4.afterPost(BridgeClient.Outcome.HttpError(400)) is BridgeClient.Delivery.Action.Abort)
    }

    @Test fun unauthorizedStreakResetsAfterOtherOutcome() {
        // 401 ثم 401 ثم إعادة → موت مؤقت ثم 401 جديدة: يُمنح استحقاق المحاولة الفورية مجدداً
        val m = BridgeClient.Delivery()
        m.beginCycle()
        assertTrue(m.afterPost(BridgeClient.Outcome.Unauthorized)
            is BridgeClient.Delivery.Action.RetryNowWithFreshToken)
        assertTrue(m.afterPost(BridgeClient.Outcome.Dead) is BridgeClient.Delivery.Action.WaitAndPost)
        m.beginCycle()
        assertTrue(m.afterPost(BridgeClient.Outcome.Unauthorized)
            is BridgeClient.Delivery.Action.RetryNowWithFreshToken)
    }

    // ---------- الرمز الطازج (H1: لا نسخة قديمة بعد --pair-token) ----------

    @Test fun tokenHolderServesNewTokenAfterInvalidation() {
        // المواصفة: تغيير الرمز في التخزين أثناء عمل الخدمة → الطلب التالي بالجديد
        var token = "a".repeat(64)
        val holder = BridgeClient.TokenHolder { token }
        assertEquals("a".repeat(64), holder.current())
        token = "b".repeat(64)
        holder.invalidate()   // ما يستدعيه مستمع التفضيلات عند أي تغيير
        assertEquals("b".repeat(64), holder.current())
    }

    @Test fun tokenHolderWithoutInvalidationServesStaleCopy() {
        // يوثّق سبب وجود مستمع التفضيلات: بلا إبطال تبقى النسخة القديمة
        var token = "a".repeat(64)
        val holder = BridgeClient.TokenHolder { token }
        assertEquals("a".repeat(64), holder.current())
        token = "b".repeat(64)
        assertEquals("a".repeat(64), holder.current())
    }

    @Test fun invalidateIsIdempotentAndSafe() {
        val holder = BridgeClient.TokenHolder { "c".repeat(64) }
        holder.invalidate()
        holder.invalidate()
        assertEquals("c".repeat(64), holder.current())
        assertFalse(holder.current().isEmpty())
    }

    // ---------- رسائل مميزة لكل صنف ----------

    @Test fun everyOutcomeHasDistinctNonEmptyTitleAndDetail() {
        val outcomes = listOf(
            BridgeClient.Outcome.Dead,
            BridgeClient.Outcome.Unauthorized,
            BridgeClient.Outcome.OldDaemon,
            BridgeClient.Outcome.HttpError(500),
            BridgeClient.Outcome.Accepted)
        val titles = outcomes.map { BridgeClient.outcomeTitle(it) }
        val details = outcomes.map { BridgeClient.outcomeDetail(it) }
        assertEquals(outcomes.size, titles.toSet().size)
        assertEquals(outcomes.size, details.toSet().size)
        titles.forEach { assertTrue(it.isNotBlank()) }
        details.forEach { assertTrue(it.isNotBlank()) }
    }
}
