package com.eiko.app

import android.service.notification.NotificationListenerService
import android.service.notification.StatusBarNotification
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.util.ArrayDeque

/**
 * M7E — قارئ الإشعارات (NotificationListenerService):
 * يلتقط الإشعارات الجديدة ويحتفظ بآخر 30 في الذاكرة فقط (بلا أي كتابة قرص،
 * بلا أي إرسال شبكي) ويعرضها الوكيل عبر GET /notifications (برمز الإقران).
 *
 * تفعيله يدوي مرة واحدة (مثل خدمة إمكانية الوصول):
 * الإعدادات ← تطبيقات خاصة ← الوصول إلى الإشعارات ← إيكو ← تشغيل.
 * الرفض فوري إن لم يُفعّل: GET /notifications يعيد connected=false.
 *
 * خصوصية: النص يُختصر (60 حرفاً) ولا يُسجَّل في ملف أبداً — الذاكرة فقط،
 * وقراءته صوتاً تحجب التطبيقات المحروسة (من جهة الوكيل).
 */
class NotificationReaderService : NotificationListenerService() {

    companion object {
        private const val TAG = "EikoNotif"
        private const val MAX_STORED = 30

        @Volatile var connected = false

        private val store = ArrayDeque<JSONObject>()

        @Synchronized
        private fun push(o: JSONObject) {
            store.addLast(o)
            while (store.size > MAX_STORED) store.removeFirst()
        }

        /** آخر الإشعارات (الأحدث أولاً) — لعرضها عبر GET /notifications */
        @Synchronized
        fun latest(limit: Int = 20): JSONArray {
            val arr = JSONArray()
            val items = store.toList().asReversed()
            for (i in 0 until minOf(limit, items.size)) {
                arr.put(items[i])
            }
            return arr
        }

        fun statusJson(): JSONObject {
            return JSONObject()
                .put("connected", connected)
                .put("count", synchronized(this) { store.size })
        }
    }

    override fun onListenerConnected() {
        super.onListenerConnected()
        connected = true
        DeviceControlService.log("قارئ الإشعارات: متصل ✓ (يحفظ آخر 30 في الذاكرة فقط)")
        Log.i(TAG, "listener connected")
    }

    override fun onListenerDisconnected() {
        super.onListenerDisconnected()
        connected = false
        DeviceControlService.log("قارئ الإشعارات: انقطع")
    }

    override fun onNotificationPosted(sbn: StatusBarNotification?) {
        if (sbn == null) return
        try {
            val extras = sbn.notification?.extras ?: return
            val title = extras.getCharSequence("android.title")?.toString() ?: ""
            val text = extras.getCharSequence("android.text")?.toString() ?: ""
            if (title.isEmpty() && text.isEmpty()) return
            val o = JSONObject()
                .put("package", sbn.packageName ?: "")
                .put("title", title.take(60))
                .put("text", text.take(60))
                .put("ts", sbn.postTime / 1000L)
            push(o)
        } catch (e: Exception) {
            Log.w(TAG, "تعذر تسجيل إشعار: ${e.message}")
        }
    }

    override fun onNotificationRemoved(sbn: StatusBarNotification?) {
        // نحتفظ بالإشعار حتى لو حُذف من الشريط — الوكيل يقرأ آخر ما ورد فقط.
    }
}
