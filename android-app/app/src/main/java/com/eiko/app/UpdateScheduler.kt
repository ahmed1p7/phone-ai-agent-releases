package com.eiko.app

import android.content.Context
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import java.util.concurrent.TimeUnit

/**
 * جدولة الفحص الدوري للتحديثات — الجزء 1: WorkManager بدل AlarmManager.
 *
 * لماذا WorkManager؟
 *  - العمل الدوري يبقى بعد إعادة تشغيل الجهاز وبعد قتل العملية — بلا شيفرة إقلاع.
 *  - يتوقف تلقائياً في وضع الاستهلاك المنخفض (Doze) ويستأنف لاحقاً — مناسب
 *    لفحص كل 6 ساعات، وسامحي مع سلوك سامسونج في قتل الخدمات الخلفية.
 *  - الفاصل قابل للضبط (ساعة كحد أدنى من WorkManager، وافتراضياً 6 ساعات).
 *
 * schedule() نفسه يُستدعى من MainActivity و من BOOT — سياسة UPDATE تجعل
 * إعادة الجدولة عملية آمنة تكراراً وتطبّق أي تغيير في الفاصل فوراً.
 */
object UpdateScheduler {

    const val WORK_NAME = "eiko_update_check"
    const val WORK_NAME_ONCE = "eiko_update_check_once"

    /** إجراء الفحص القديم (بقي في manifest للتوافق — يحوّل الآن إلى عمل WorkManager) */
    const val ACTION_CHECK_LEGACY = "com.eiko.app.action.CHECK_UPDATE"

    /** الفاصل الحالي (ساعات) من الإعدادات — افتراضياً 6، داخل حدود 1..72 */
    fun intervalHours(context: Context): Long {
        val prefs = context.getSharedPreferences(UpdateConfig.PREFS, Context.MODE_PRIVATE)
        val raw = prefs.getLong(UpdateConfig.KEY_INTERVAL_HOURS, UpdateConfig.DEFAULT_INTERVAL_HOURS)
        return UpdateConfig.clampIntervalHours(raw)
    }

    /** تغيير الفاصل من شاشة الإعدادات — يحفظ ثم يعيد الجدولة فوراً */
    fun setInterval(context: Context, hours: Long) {
        val clamped = UpdateConfig.clampIntervalHours(hours)
        context.getSharedPreferences(UpdateConfig.PREFS, Context.MODE_PRIVATE)
            .edit().putLong(UpdateConfig.KEY_INTERVAL_HOURS, clamped).apply()
        schedule(context)
    }

    /** جدولة الفحص الدوري (آمن للتكرار — يحدّث الفاصل إن تغيّر) */
    fun schedule(context: Context) {
        val hours = intervalHours(context)
        val request = PeriodicWorkRequestBuilder<UpdateWorker>(hours, TimeUnit.HOURS).build()
        WorkManager.getInstance(context).enqueueUniquePeriodicWork(
            WORK_NAME, ExistingPeriodicWorkPolicy.UPDATE, request
        )
    }

    /** فحص فوري لمرة واحدة (زر «تحقق من التحديثات» أو فحص عند الفتح) */
    fun runOnce(context: Context) {
        val request = OneTimeWorkRequestBuilder<UpdateWorker>().build()
        WorkManager.getInstance(context).enqueueUniqueWork(
            WORK_NAME_ONCE, ExistingWorkPolicy.REPLACE, request
        )
    }

    fun cancel(context: Context) {
        WorkManager.getInstance(context).cancelUniqueWork(WORK_NAME)
    }
}
