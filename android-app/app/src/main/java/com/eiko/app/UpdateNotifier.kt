package com.eiko.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build

/**
 * إشعار «يتوفر تحديث» — الضغط عليه يفتح شاشة التحديث ويبدأ التحميل.
 */
object UpdateNotifier {

    fun show(context: Context, info: UpdateInfo) {
        val mgr = context.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager

        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val channel = NotificationChannel(
                UpdateConfig.CHANNEL_ID,
                UpdateConfig.CHANNEL_NAME,
                NotificationManager.IMPORTANCE_DEFAULT
            ).apply {
                description = "إشعار عند صدور إصدار جديد من إيكو"
            }
            mgr.createNotificationChannel(channel)
        }

        val pi = PendingIntent.getActivity(
            context,
            info.versionCode,
            UpdateActivity.intent(context, info),
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )

        val title = context.getString(R.string.update_notif_title)
        val text = context.getString(R.string.update_notif_text, info.versionName)

        val notification = Notification.Builder(context, UpdateConfig.CHANNEL_ID)
            .setSmallIcon(R.drawable.ic_stat_update)
            .setContentTitle(title)
            .setContentText(text)
            .setStyle(
                Notification.BigTextStyle().bigText(
                    text + "\n" + context.getString(R.string.update_notif_action)
                )
            )
            .setContentIntent(pi)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .build()

        mgr.notify(info.versionCode, notification)
    }
}
