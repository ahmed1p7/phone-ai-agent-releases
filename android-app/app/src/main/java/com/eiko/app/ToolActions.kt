package com.eiko.app

import android.app.AlarmClock
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraManager
import android.media.AudioManager
import android.net.Uri
import android.os.BatteryManager
import android.provider.Settings
import android.view.KeyEvent
import androidx.core.content.FileProvider
import org.json.JSONObject
import java.io.File

/**
 * v2 القسم 10 — إجراءات أدوات الجهاز في التطبيق (تنفَّذ كلها عبر POST /action
 * من Termux برمز الإقران X-Eiko-Token):
 *   set_alarm / set_timer  → AlarmClock Intents
 *   media_control          → أفضل جهد (AudioManager.dispatchMediaKeyEvent) وإن
 *                            رفض أندرويد نرجع خطأً واضحاً لا صمتاً (قيد 4)
 *   play_media             → ACTION_VIEW عبر FileProvider (مجلدات المشاركة فقط)
 *   open_settings_panel     → لوحات Settings.Panel (أندرويد 14: لا تبديل مباشر)
 *   torch / battery / clipboard_get / clipboard_set
 */
object ToolActions {

    private fun ok(detail: String): JSONObject =
        JSONObject().put("ok", true).put("detail", detail)

    private fun err(msg: String): JSONObject =
        JSONObject().put("ok", false).put("error", msg)

    /** نبهني الساعة 7 [صباحاً] → AlarmClock.ACTION_SET_ALARM + SKIP_UI */
    fun setAlarm(ctx: Context, args: JSONObject): JSONObject {
        val hour = args.optInt("hour", -1)
        val minute = args.optInt("minute", 0)
        if (hour < 0 || hour > 23 || minute < 0 || minute > 59) {
            return err("set_alarm يحتاج hour (0-23) وminute (0-59)")
        }
        return try {
            val i = Intent(AlarmClock.ACTION_SET_ALARM).apply {
                putExtra(AlarmClock.EXTRA_HOUR, hour)
                putExtra(AlarmClock.EXTRA_MINUTES, minute)
                putExtra(AlarmClock.EXTRA_MESSAGE, args.optString("message", ""))
                putExtra(AlarmClock.EXTRA_SKIP_UI, true)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            ctx.startActivity(i)
            ok("ضُبط منبه ${"%02d".format(hour)}:${"%02d".format(minute)}")
        } catch (e: Exception) {
            err("تعذر ضبط المنبه (تحقق أن تطبيق الساعة مثبت): ${e.message}")
        }
    }

    /** ذكرني بعد 10 دقائق → AlarmClock.ACTION_SET_TIMER */
    fun setTimer(ctx: Context, args: JSONObject): JSONObject {
        val seconds = args.optInt("seconds", 0)
        if (seconds <= 0) return err("set_timer يحتاج seconds أكبر من 0")
        return try {
            val i = Intent(AlarmClock.ACTION_SET_TIMER).apply {
                putExtra(AlarmClock.EXTRA_LENGTH, seconds)
                putExtra(AlarmClock.EXTRA_MESSAGE, args.optString("message", "مؤقت إيكو"))
                putExtra(AlarmClock.EXTRA_SKIP_UI, true)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            ctx.startActivity(i)
            ok("مؤقت بعد $seconds ثانية")
        } catch (e: Exception) {
            err("تعذر ضبط المؤقت: ${e.message}")
        }
    }

    /**
     * التحكم في المشغل: play/pause/next/previous.
     * أندرويد 14 يقيد التحكم في جلسات وسائط الغير — نحاول مفاتيح الوسائط
     * وإن رفض النظام نرجع سبباً واضحاً بدل فشل صامت.
     */
    fun mediaControl(ctx: Context, args: JSONObject): JSONObject {
        val op = args.optString("op", "").lowercase()
        val key = when (op) {
            "play" -> KeyEvent.KEYCODE_MEDIA_PLAY
            "pause" -> KeyEvent.KEYCODE_MEDIA_PAUSE
            "play_pause" -> KeyEvent.KEYCODE_MEDIA_PLAY_PAUSE
            "next" -> KeyEvent.KEYCODE_MEDIA_NEXT
            "previous", "prev" -> KeyEvent.KEYCODE_MEDIA_PREVIOUS
            "stop" -> KeyEvent.KEYCODE_MEDIA_STOP
            else -> return err("op يجب أن تكون play|pause|play_pause|next|previous|stop")
        }
        return try {
            val am = ctx.getSystemService(Context.AUDIO_SERVICE) as AudioManager
            am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_DOWN, key))
            am.dispatchMediaKeyEvent(KeyEvent(KeyEvent.ACTION_UP, key))
            ok("أُرسل أمر الوسائط: $op")
        } catch (e: SecurityException) {
            err("رفض أندرويد التحكم في وسائط تطبيق آخر (${e.message}) — استخدم أزرار الإشعار")
        } catch (e: Exception) {
            err("تعذر إرسال أمر الوسائط: ${e.message}")
        }
    }

    /** تشغيل ملف صوت/فيديو من التخزين العام عبر FileProvider */
    fun playMedia(ctx: Context, args: JSONObject): JSONObject {
        val path = args.optString("path", "").trim()
        if (path.isEmpty()) return err("play_media يحتاج path")
        val file = File(path)
        if (!file.exists()) return err("الملف غير موجود: $path")
        return try {
            val uri: Uri = FileProvider.getUriForFile(
                ctx, "com.eiko.app.fileprovider", file)
            val mime = if (args.optString("mime", "").isNotEmpty()) args.optString("mime")
            else guessMime(path)
            val i = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(uri, mime)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            }
            ctx.startActivity(i)
            ok("شُغّل ${file.name}")
        } catch (e: Exception) {
            err("تعذر تشغيل الملف (${e.message}) — تأكد أن المسار داخل مجلدات المشاركة")
        }
    }

    private fun guessMime(path: String): String {
        val p = path.lowercase()
        return when {
            p.endsWith(".mp3") || p.endsWith(".m4a") || p.endsWith(".ogg") ||
                p.endsWith(".wav") || p.endsWith(".flac") -> "audio/*"
            p.endsWith(".mp4") || p.endsWith(".mkv") || p.endsWith(".avi") ||
                p.endsWith(".mov") || p.endsWith(".webm") -> "video/*"
            else -> "*/*"
        }
    }

    /**
     * فتح لوحة الإعدادات (أندرويد 14: لا تبديل مباشر للواي فاي/البلوتوث من
     * تطبيق خارجي — نفتح اللوحة المخصصة فيضغط المستخدم التبديل).
     */
    fun openSettingsPanel(ctx: Context, args: JSONObject): JSONObject {
        val panel = args.optString("panel", "").lowercase()
        return try {
            val action = when (panel) {
                "internet", "wifi" -> Settings.Panel.ACTION_INTERNET_CONNECTIVITY
                "nfc" -> Settings.Panel.ACTION_NFC
                "volume" -> Settings.Panel.ACTION_VOLUME
                else -> Settings.ACTION_BLUETOOTH_SETTINGS
            }
            val i = Intent(action).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            ctx.startActivity(i)
            ok("فتحت لوحة الإعدادات: $panel")
        } catch (e: Exception) {
            err("تعذر فتح لوحة الإعدادات: ${e.message}")
        }
    }

    /** الكشاف: CameraManager.setTorchMode (احتياط عند غياب termux-torch) */
    fun torch(ctx: Context, args: JSONObject): JSONObject {
        val state = when (args.optString("state", "on").lowercase()) {
            "on", "1", "true" -> true
            else -> false
        }
        return try {
            val cm = ctx.getSystemService(Context.CAMERA_SERVICE) as CameraManager
            val id = cm.cameraIdList.firstOrNull { id ->
                cm.getCameraCharacteristics(id)
                    .get(CameraCharacteristics.FLASH_INFO_AVAILABLE) == true
            } ?: return err("لا مصباح على هذا الجهاز")
            cm.setTorchMode(id, state)
            ok(if (state) "الكشاف يعمل" else "أُطفئ الكشاف")
        } catch (e: Exception) {
            err("تعذر تشغيل الكشاف (${e.message}) — جرّب termux-torch")
        }
    }

    /** البطارية من البث اللزج ACTION_BATTERY_CHANGED (بلا أذونات) */
    fun battery(ctx: Context): JSONObject {
        return try {
            val ifilter = IntentFilter(Intent.ACTION_BATTERY_CHANGED)
            val status = ctx.registerReceiver(null, ifilter)
                ?: return err("تعذر قراءة حالة البطارية")
            val level = status.getIntExtra(BatteryManager.EXTRA_LEVEL, -1)
            val scale = status.getIntExtra(BatteryManager.EXTRA_SCALE, 100)
            val plugged = status.getIntExtra(BatteryManager.EXTRA_PLUGGED, 0)
            val pct = if (level >= 0) level * 100 / scale else -1
            val charging = plugged == BatteryManager.BATTERY_PLUGGED_AC ||
                plugged == BatteryManager.BATTERY_PLUGGED_USB ||
                plugged == BatteryManager.BATTERY_PLUGGED_WIRELESS
            JSONObject()
                .put("ok", true)
                .put("detail", "البطارية $pct%${if (charging) " (على الشاحن)" else ""}")
                .put("percentage", pct)
                .put("charging", charging)
        } catch (e: Exception) {
            err("تعذر قراءة البطارية: ${e.message}")
        }
    }

    /**
     * الحافظة: القراءة من تطبيق في الخلفية مقيدة منذ أندرويد 10 —
     * نحاول وإن رجعت فارغة نوضح السبب (termux-clipboard-get أكثر موثوقية).
     */
    fun clipboardGet(ctx: Context): JSONObject {
        return try {
            val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            val text = cm.primaryClip?.getItemAt(0)?.coerceText()?.toString() ?: ""
            if (text.isEmpty()) {
                err("لم أقرأ الحافظة من الخلفية (قيود أندرويد) — استخدم termux-clipboard-get")
            } else {
                JSONObject().put("ok", true).put("detail", "في الحافظة: $text")
                    .put("text", text)
            }
        } catch (e: Exception) {
            err("تعذر قراءة الحافظة: ${e.message}")
        }
    }

    fun clipboardSet(ctx: Context, args: JSONObject): JSONObject {
        val text = args.optString("text", "")
        if (text.isEmpty()) return err("clipboard_set يحتاج text")
        return try {
            val cm = ctx.getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText("eiko", text))
            ok("نُسخ إلى الحافظة")
        } catch (e: Exception) {
            err("تعذر ضبط الحافظة: ${e.message}")
        }
    }
}
