package com.eiko.app

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * يستقبل إقلاع الجهاز (وطلبات الفحص الفوري) ويعيد جدولة فحص التحديثات.
 *
 * الجزء 1 — WorkManager يحفظ العمل الدوري عبر إعادة التشغيل تلقائياً،
 * لذا الإقلاع هنا مجرد ضمان إضافي (إعادة جدولة بسياسة UPDATE آمنة دائماً).
 * الفحص نفسه صار داخل UpdateWorker (خيط خلفي كامل) بدل goAsync الذي
 * كان محدوداً بعشر ثوان وكان يفشل أحياناً عند بطء شبكة GitHub.
 */
class UpdateCheckReceiver : BroadcastReceiver() {

    override fun onReceive(context: Context, intent: Intent) {
        val app = context.applicationContext
        when (intent.action) {
            Intent.ACTION_BOOT_COMPLETED -> UpdateScheduler.schedule(app)
            UpdateScheduler.ACTION_CHECK_LEGACY -> UpdateScheduler.runOnce(app)
        }
    }
}
