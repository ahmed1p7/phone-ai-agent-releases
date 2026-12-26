package com.eiko.app

import android.content.Context
import androidx.work.Worker
import androidx.work.WorkerParameters

/**
 * الجزء 1 — فاحص التحديثات الدوري عبر WorkManager:
 * يفحص قناة الإصدارات (افتراضياً كل 6 ساعات — قابل للضبط من الإعدادات)،
 * وإن وُجد إصدار أحدث يعرض إشعاراً يحمل رقم الإصدار وملاحظاته.
 *
 * التثبيت لا يبدأ أبداً من هنا بصمت — الضغط على الإشعار يفتح UpdateActivity
 * التي تعرض الإصدار والملاحظات ثم تطلب تأكيد المستخدم قبل التحميل والتثبيت.
 *
 * ملاحظة: Worker يعمل في خيط خلفي يوفره WorkManager — الفحص المتزامن
 * (UpdateChecker.checkNow) آمن هنا، على عكس BroadcastReceiver الذي
 * كان محدوداً بعشر ثوان (سبب أخطاء "فشل الفحص المجدول" المتقطعة).
 */
class UpdateWorker(context: Context, params: WorkerParameters) : Worker(context, params) {

    override fun doWork(): Result {
        return try {
            val info = UpdateChecker.checkNow()
            if (info != null) {
                UpdateNotifier.show(applicationContext, info)
            }
            Result.success()
        } catch (e: Exception) {
            // شبكة/حد طلبات — يعيد WorkManager المحاولة لاحقاً بجدول أُسّي
            Result.retry()
        }
    }
}
