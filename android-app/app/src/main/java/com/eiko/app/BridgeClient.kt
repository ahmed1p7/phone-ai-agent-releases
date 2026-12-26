package com.eiko.app

/**
 * الوحدة 1 — منطق جسر التطبيق → الوكيل الدائم (نقي بلا أندرويد — قابل للاختبار في JVM).
 *
 * جذر مشكلة «سمع كلمة التنبيه لكن الوكيل غير متصل» كان أن كل الأعطال تُختزل
 * في رسالة واحدة عامة: اتصال مرفوض (الوكيل متوقف)، و401 (رمز إقران لا
 * يطابق)، و404 (وكيل قديم لا يعرف /wake-command) — كلها تُعرض «غير متصل»
 * فيُضلَّل المستخدم. هذا الملف يفصل القرار عن التنفيذ: التصنيف والجدولة
 * وآلة حالة التسليم وحامل الرمز الطازج تُختبر هنا بلا شبكة ولا هاتف،
 * والخدمة (WakeWordService) لا تزيد على تشغيلها.
 *
 * المواصفة المطبقة حرفياً:
 *  - بوابة صحة قبل الإرسال: GET /health بلا رمز (فورية ثم 500ms → 1s → 2s).
 *  - رمز إقران طازج قبل كل POST (يُقرأ من المصدر لحظة الإرسال — لا نسخ onCreate).
 *  - إعادة إرسال دورية كل 3 ثوان داخل نافذة 30 ثانية (10 دورات كحد أقصى).
 *  - 401 → إعادة قراءة الرمز ومحاولة فورية واحدة ثم إيقاف برسالة إقران صريحة.
 *  - 404 → إيقاف فوري برسالة «حدّث الوكيل» (تطبيق حديث مع وكيل قديم = جذر الخلل).
 */
object BridgeClient {

    // نقاط الوكيل الدائم على الهاتف نفسه — loopback فقط (v7+: المسار الموحد)
    const val HEALTH_URL = "http://127.0.0.1:8090/health"
    const val COMMAND_URL = "http://127.0.0.1:8090/wake-command"

    /** بوابة الصحة: محاولة فورية ثم 3 إعادات بفواصل 500ms → 1s → 2s */
    val HEALTH_BACKOFF_MS = longArrayOf(500, 1000, 2000)

    /** دورة إرسال الأمر: كل 3 ثوان داخل نافذة 30 ثانية */
    const val COMMAND_RETRY_DELAY_MS = 3000L
    const val COMMAND_RETRY_WINDOW_MS = 30000L

    fun commandMaxAttempts(): Int = (COMMAND_RETRY_WINDOW_MS / COMMAND_RETRY_DELAY_MS).toInt()

    // ================= تصنيف النتيجة =================

    /** صنف فشل/نجاح إرسال واحد — لكل صنف سبب وإجراء مختلف (لا «غير متصل» عامة) */
    sealed class Outcome {
        /** لا اتصال بـ 8090 — الوكيل متوقف (لم يبدأ أو قتله النظام بعد إطفاء الشاشة) */
        object Dead : Outcome()
        /** 401 — رمز الإقران لا يطابق (أعِد الإقران بالأمر --pair-token) */
        object Unauthorized : Outcome()
        /** 404 — مسار غير معروف: وكيل قديم على /command لا يعرف /wake-command */
        object OldDaemon : Outcome()
        /** رد HTTP آخر غير متوقع */
        data class HttpError(val code: Int) : Outcome()
        /** 200 — الوكيل استلم الأمر وصفّه في الطابور */
        object Accepted : Outcome()
    }

    /** تصنيف كود HTTP واحد: null = لا اتصال أصلاً (الاستثناء قُبض في الخدمة) */
    fun classify(code: Int?): Outcome = when (code) {
        null -> Outcome.Dead
        200 -> Outcome.Accepted
        401 -> Outcome.Unauthorized
        404 -> Outcome.OldDaemon
        else -> Outcome.HttpError(code)
    }

    /** عنوان الإشعار/السجل لكل صنف */
    fun outcomeTitle(outcome: Outcome): String = when (outcome) {
        is Outcome.Dead -> "أمرك لم يصل — وكيل إيكو متوقف"
        is Outcome.Unauthorized -> "رمز الإقران لا يطابق"
        is Outcome.OldDaemon -> "نسخة الوكيل قديمة — حدّثها"
        is Outcome.HttpError -> "رد غير متوقع من الوكيل (HTTP ${outcome.code})"
        is Outcome.Accepted -> "سُلِّم الأمر"
    }

    /** الإجراء المقترح لكل صنف (نص إشعار الفشل) */
    fun outcomeDetail(outcome: Outcome): String = when (outcome) {
        is Outcome.Dead -> "اضغط «تشغيل الوكيل»، أو في Termux: python eiko.py --daemon-start"
        is Outcome.Unauthorized -> "انسخ الرمز من التطبيق ثم في Termux: python eiko.py --pair-token <الرمز>"
        is Outcome.OldDaemon -> "في Termux: cd ~/eiko/termux && git pull ثم أعد المحاولة"
        is Outcome.HttpError -> "أعد المحاولة — إن تكرر راجع ~/eiko-daemon.log في Termux"
        is Outcome.Accepted -> "الوكيل بدأ تنفيذ الأمر"
    }

    // ================= نتيجة POST =================

    /** نتيجة POST واحد: صنف الرد + جسم النص (يوجَد عند 200 فقط) */
    data class PostResult(val outcome: Outcome, val body: String?)

    // ================= آلة حالة التسليم =================

    /**
     * آلة حالة التسليم (نقية — تُختبر بلا شبكة): الخدمة تُبلغ الآلة بنتيجة
     * كل إرسال (أو Dead عند فشل بوابة الصحة) فتقرر الآلة الخطوة التالية.
     * المنطق المدفون سابقاً في try/catch واحد أصبح هنا مرئياً ومختبراً.
     */
    class Delivery(private val maxAttempts: Int = commandMaxAttempts()) {

        /** قرار الآلة بعد كل نتيجة */
        sealed class Action {
            /** نجح التسليم — انتهى بسلام */
            class Delivered(val outcome: Outcome) : Action()
            /** توقف برسالة السبب — لا مزيد من المحاولات المفيدة */
            class Abort(val outcome: Outcome) : Action()
            /** 401: أعد قراءة الرمز الطازج وأرسل فوراً (مرة واحدة فقط) */
            object RetryNowWithFreshToken : Action()
            /** انصب 3 ثوان ثم دورة إرسال جديدة (الوكيل قد يُحيا خلالها) */
            object WaitAndPost : Action()
        }

        private var cycles = 0
        private var unauthorizedStreak = 0

        /** بداية دورة جديدة: هل بقيت دورات في نافذة الـ30 ثانية؟ */
        fun beginCycle(): Boolean {
            if (cycles >= maxAttempts) return false
            cycles++
            return true
        }

        /** القرار بعد نتيجة إرسال (أو Dead عند فشل بوابة الصحة في بداية الدورة) */
        fun afterPost(outcome: Outcome): Action = when (outcome) {
            is Outcome.Accepted -> Action.Delivered(outcome)
            is Outcome.OldDaemon -> Action.Abort(outcome)
            is Outcome.Unauthorized -> {
                unauthorizedStreak++
                if (unauthorizedStreak >= 2) Action.Abort(outcome)
                else Action.RetryNowWithFreshToken
            }
            is Outcome.Dead -> {
                unauthorizedStreak = 0
                if (cycles >= maxAttempts) Action.Abort(outcome) else Action.WaitAndPost
            }
            is Outcome.HttpError -> {
                // 5xx عابر يستحق إعادة (الوكيل قد يسترد) — 4xx خطأ طلب لا يتغير بالإعادة
                unauthorizedStreak = 0
                if (outcome.code >= 500 && cycles < maxAttempts) Action.WaitAndPost
                else Action.Abort(outcome)
            }
        }
    }

    // ================= الرمز الطازج =================

    /**
     * حامل رمز الإقران: قراءة طازجة عند أول استخدام بعد كل إبطال. مستمع
     * تفضيلات الخدمة (OnSharedPreferenceChangeListener على ملف رمز الإقران)
     * يستدعي invalidate() عند أي تغيير — فالطلب التالي يقرأ الرمز الجديد
     * حتماً حتى لو تغيّر لحظة إرسال الطلب السابق.
     */
    class TokenHolder(private val read: () -> String) {
        @Volatile private var cached: String? = null

        fun invalidate() { cached = null }

        fun current(): String = cached ?: read().also { cached = it }
    }
}
