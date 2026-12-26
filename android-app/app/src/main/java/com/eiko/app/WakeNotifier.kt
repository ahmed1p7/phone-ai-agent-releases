package com.eiko.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent

/**
 * M3/الوحدة 1 — إشعارات فشل كلمة التنبيه.
 *
 * قبل الوحدة 1: رسالة واحدة عامة («الوكيل غير متصل») لكل الأعطال — فكان
 * 404 لوكيل قديم و401 لرمز لا يطابق وموت الوكيل وعدم بدء الخدمة كلها
 * تبدو سبباً واحداً مضللاً. الآن لكل سبب إشعاره الخاص وأزراره:
 *  - فشل تسليم أمر (notifyCommandFailed): [إعادة إرسال الأمر] + [تشغيل الوكيل].
 *  - الخدمة نفسها لم تبدأ (notifyWakeNeedsStart): [فتح التطبيق] مرة.
 */
object WakeNotifier {

    private const val CHANNEL_ID = "eiko_wake_alerts"
    const val FAILED_NOTIFICATION_ID = 1003
    private const val NEEDS_START_NOTIFICATION_ID = 1004

    private fun manager(context: Context): NotificationManager =
        context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

    private fun ensureChannel(context: Context) {
        if (android.os.Build.VERSION.SDK_INT >= 26) {
            manager(context).createNotificationChannel(
                NotificationChannel(CHANNEL_ID, "تنبيهات كلمة التنبيه",
                    NotificationManager.IMPORTANCE_DEFAULT))
        }
    }

    private fun piFlags(): Int =
        if (android.os.Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE else 0

    private fun builder(context: Context): Notification.Builder =
        if (android.os.Build.VERSION.SDK_INT >= 26) Notification.Builder(context, CHANNEL_ID)
        else @Suppress("DEPRECATION") Notification.Builder(context)

    /** إخفاء إشعار الفشل (بعد إعادة الإرسال أو فتح التطبيق من زره) */
    fun cancel(context: Context) {
        try { manager(context).cancel(FAILED_NOTIFICATION_ID) } catch (_: Exception) {}
    }

    /**
     * إشعار فشل تسليم أمر كلمة التنبيه — العنوان والنص من صنف الفشل الفعلي
     * (BridgeClient.Outcome) مع زرّي إصلاح: [إعادة إرسال الأمر] يعيد آخر أمر،
     * و[تشغيل الوكيل] يفتح Termux ويشغّل الوكيل (TermuxLauncher).
     */
    fun notifyCommandFailed(context: Context, outcome: BridgeClient.Outcome) {
        ensureChannel(context)
        val flags = piFlags()

        val openApp = PendingIntent.getActivity(context, 0,
            Intent(context, MainActivity::class.java), flags)
        val retry = PendingIntent.getService(context, 2,
            Intent(context, WakeWordService::class.java)
                .setAction(WakeWordService.ACTION_RETRY_COMMAND), flags)
        val startAgent = PendingIntent.getActivity(context, 3,
            Intent(context, MainActivity::class.java)
                .putExtra(TermuxLauncher.EXTRA_START, true), flags)

        val n = builder(context)
            .setContentTitle(BridgeClient.outcomeTitle(outcome))
            .setContentText(BridgeClient.outcomeDetail(outcome))
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentIntent(openApp)
            .setAutoCancel(true)
            .apply {
                if (outcome is BridgeClient.Outcome.Unauthorized) {
                    // الرمز لا يطابق — إعادة الإرسال بنفس الرمز بلا فائدة: افتح التطبيق
                    addAction(0, "فتح التطبيق", openApp)
                } else {
                    addAction(0, "إعادة إرسال الأمر", retry)
                    addAction(0, "تشغيل الوكيل", startAgent)
                }
            }
            .build()
        try { manager(context).notify(FAILED_NOTIFICATION_ID, n) } catch (_: Exception) {}
    }

    /**
     * الوحدة 1 — الخدمة نفسها لم تبدأ (صلاحية الميكروفون مرفوضة أو قيود بدء
     * الخدمات من الخلفية في أندرويد 14): ضغطة واحدة على الإشعار تفتح التطبيق
     * فتُفعَّل الخدمة (نفس وعد التعليق في onServiceConnected).
     */
    fun notifyWakeNeedsStart(context: Context) {
        ensureChannel(context)
        val openApp = PendingIntent.getActivity(context, 0,
            Intent(context, MainActivity::class.java), piFlags())
        val n = builder(context)
            .setContentTitle("خدمة «يا إيكو» لم تبدأ")
            .setContentText("افتح تطبيق إيكو مرة لتفعيل الاستماع (صلاحية الميكروفون أو قيود الخلفية)")
            .setSmallIcon(android.R.drawable.ic_dialog_info)
            .setContentIntent(openApp)
            .setAutoCancel(true)
            .build()
        try { manager(context).notify(NEEDS_START_NOTIFICATION_ID, n) } catch (_: Exception) {}
    }
}
