package com.eiko.app

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager

/**
 * الوحدة 1 — زر «تشغيل الوكيل» من إشعار فشل التسليم: تشغيل وكيل Termux
 * من داخل التطبيق. مساران، نجرّب الأقوى أولاً ثم الاحتياط:
 *
 * ١) intent خدمة RUN_COMMAND في Termux (المسار الرسمي الموثق):
 *    يتطلب منك مرة واحدة (adb أو توثيق README):
 *      adb shell pm grant com.eiko.app com.termux.permission.RUN_COMMAND
 *    وقبول التطبيقات الخارجية في Termux:
 *      echo "allow-external-apps=true" >> ~/.termux/termux.properties
 *
 * ٢) الاحتياط: فتح Termux نفسه على الشاشة — أنت حاضر فتشغّل الوكيل بضغطة
 *    (أو يعتمد على سكربت الإقلاع إن رُكّب).
 *
 * الإحياء الدوري الكامل بـ WorkManager كل 15 دقيقة هو الوحدة 3 — هذا زر
 * الطوارئ فقط، ولا يستثني أبداً (يرجع وصف ما جرى للسجل دائماً).
 */
object TermuxLauncher {

    /** مفتاح extra الذي يفتح الشاشة ثم يشغّل الوكيل (من إشعار الفشل) */
    const val EXTRA_START = "start_termux_agent"

    private const val RUN_COMMAND_PERMISSION = "com.termux.permission.RUN_COMMAND"

    /** مسارات سكربت المشرف المعروفة — README يوصي بالاستنساخ في ~/eiko */
    private val DAEMON_SCRIPTS = listOf(
        "/data/data/com.termux/files/home/eiko/termux/eiko-daemon.sh",
        "/data/data/com.termux/files/home/phone-ai-agent/termux/eiko-daemon.sh"
    )

    /** يرجع وصف ما جرى (يُسجَّل) — لا يستثني أبداً */
    fun startAgent(context: Context): String {
        val granted = try {
            context.checkSelfPermission(RUN_COMMAND_PERMISSION) ==
                    PackageManager.PERMISSION_GRANTED
        } catch (_: Exception) {
            false
        }
        if (granted) {
            for (script in DAEMON_SCRIPTS) {
                try {
                    val intent = Intent("com.termux.RUN_COMMAND").apply {
                        component = ComponentName("com.termux", "com.termux.app.RunCommandService")
                        putExtra("com.termux.RUN_COMMAND_PATH", script)
                        putExtra("com.termux.RUN_COMMAND_WORKDIR", script.substringBeforeLast('/'))
                    }
                    context.startService(intent)
                    return "أُرسل أمر التشغيل إلى Termux (RUN_COMMAND): ${script.substringAfterLast('/')}"
                } catch (_: Exception) {
                    // المسار التالي أو الاحتياط
                }
            }
        }
        return try {
            context.startActivity(Intent().apply {
                component = ComponentName("com.termux", "com.termux.app.TermuxActivity")
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            })
            "فُتح Termux — نفّذ فيه: python eiko.py --daemon-start"
        } catch (_: Exception) {
            "لم أجد Termux مثبتاً — ثبّته من F-Droid ثم شغّل الوكيل يدوياً"
        }
    }
}
