package com.eiko.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.os.Build
import android.os.IBinder
import android.os.PowerManager

/**
 * الميزة 5 — خدمة البقاء الأمامية (foregroundServiceType=specialUse):
 * إشعار دائم منخفض الأولوية + قفل إيقاظ جزئي (PARTIAL_WAKE_LOCK) يبقي
 * المعالج متاحاً مع إطفاء الشاشة — فيبقى وكيل Termux الدائم (termux-wake-lock
 * يحرس من الجهة الأخرى) وقناة 8090/8080 حية على Samsung A54.
 * لا تسمع شيئاً ولا تلمس الشاشة — مجرد حضور دائم يمنع النظام قتل الخدمات.
 *
 * تُبدأ تلقائياً من الشاشة الرئيسية عند فتح التطبيق، وتُحرر نظيفاً في onDestroy.
 */
class KeepAliveService : Service() {

    private var wakeLock: PowerManager.WakeLock? = null

    override fun onCreate() {
        super.onCreate()
        val notification = buildNotification()
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIF_ID, notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTIF_ID, notification)
        }
        acquireWakeLock()
        active = true
        DeviceControlService.log("خدمة البقاء: تعمل — قفل إيقاظ جزئي يحمي وكيل Termux")
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        // START_STICKY: يعيد النظام تشغيلها إن قتلها ضغط الذاكرة
        return START_STICKY
    }

    override fun onDestroy() {
        releaseWakeLock()
        active = false
        DeviceControlService.log("خدمة البقاء: أُوقفت")
        super.onDestroy()
    }

    override fun onBind(intent: Intent?): IBinder? = null

    /** قفل إيقاظ جزئي بلا مهلة — يُحرر نظيفاً في onDestroy */
    private fun acquireWakeLock() {
        try {
            val pm = getSystemService(POWER_SERVICE) as PowerManager
            wakeLock = pm.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "eiko:keepalive").apply {
                setReferenceCounted(false)
                acquire()
            }
        } catch (_: Exception) {
        }
    }

    private fun releaseWakeLock() {
        try {
            wakeLock?.let { if (it.isHeld) it.release() }
        } catch (_: Exception) {
        }
        wakeLock = null
    }

    private fun buildNotification(): Notification {
        if (Build.VERSION.SDK_INT >= 26) {
            val nm = getSystemService(NOTIFICATION_SERVICE) as NotificationManager
            nm.createNotificationChannel(NotificationChannel(
                CHANNEL_ID, getString(R.string.keep_alive_notif_title),
                NotificationManager.IMPORTANCE_MIN))
        }
        val piFlags = if (Build.VERSION.SDK_INT >= 23)
            PendingIntent.FLAG_IMMUTABLE else 0
        val openApp = PendingIntent.getActivity(this, 0,
            Intent(this, MainActivity::class.java), piFlags)
        val builder = if (Build.VERSION.SDK_INT >= 26)
            Notification.Builder(this, CHANNEL_ID)
        else
            @Suppress("DEPRECATION") Notification.Builder(this)
        return builder
            .setContentTitle(getString(R.string.keep_alive_notif_title))
            .setContentText(getString(R.string.keep_alive_notif_text))
            .setSmallIcon(android.R.drawable.ic_lock_idle_lock)
            .setContentIntent(openApp)
            .setOngoing(true)
            .setPriority(Notification.PRIORITY_MIN)
            .build()
    }

    companion object {
        const val NOTIF_ID = 1005
        private const val CHANNEL_ID = "eiko_keep_alive"

        @Volatile var active = false

        /** بدء الخدمة (من الشاشة الرئيسية) — بلا بطل إن كانت تعمل أصلاً */
        fun requestStart(context: Context) {
            try {
                context.startForegroundService(Intent(context, KeepAliveService::class.java))
            } catch (_: Exception) {
                // قيود بدء الخدمات من الخلفية — لا تُبدأ هنا، لا كارثة
            }
        }
    }
}
