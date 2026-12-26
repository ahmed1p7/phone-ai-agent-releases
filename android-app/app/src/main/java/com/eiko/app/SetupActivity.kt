package com.eiko.app

import androidx.appcompat.app.AppCompatActivity
import android.content.Intent
import android.os.Bundle
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.TextView
import android.widget.Toast

/**
 * الجزء 2 — دليل الإعداد الأول (خطوة بخطوة):
 * ١) خدمة إمكانية الوصول  ٢) الوصول إلى الإشعارات  ٣) الميكروفون
 * ٤) استثناء البطارية  ٥) نموذج كلمة التنبيه  ٦) الإقران مع Termux
 *
 * كل خطوة تعرض حالتها الحالية (تمت / لم تتم) وزر تنفيذ يقود لإعدادات النظام
 * أو للشاشة المطلوبة — والمسح يتجدد عند كل رجوع لهذه الشاشة (onResume).
 * تفتح تلقائياً عند أول تشغيل، وتُغلق نهائياً بزر «إنهاء الإعداد».
 */
class SetupActivity : AppCompatActivity() {

    private lateinit var stepAccessibility: TextView
    private lateinit var stepNotifications: TextView
    private lateinit var stepMicrophone: TextView
    private lateinit var stepBattery: TextView
    private lateinit var stepModel: TextView
    private lateinit var stepPair: TextView
    private lateinit var setupDoneText: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_setup)

        stepAccessibility = findViewById(R.id.stepAccessibility)
        stepNotifications = findViewById(R.id.stepNotifications)
        stepMicrophone = findViewById(R.id.stepMicrophone)
        stepBattery = findViewById(R.id.stepBattery)
        stepModel = findViewById(R.id.stepModel)
        stepPair = findViewById(R.id.stepPair)
        setupDoneText = findViewById(R.id.setupDoneText)

        findViewById<Button>(R.id.btnStepAccessibility).setOnClickListener {
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }
        findViewById<Button>(R.id.btnStepNotifications).setOnClickListener {
            startActivity(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS.let { Intent(it) })
        }
        findViewById<Button>(R.id.btnStepMicrophone).setOnClickListener {
            requestPermissions(arrayOf(android.Manifest.permission.RECORD_AUDIO), REQ_MIC_SETUP)
        }
        findViewById<Button>(R.id.btnStepBattery).setOnClickListener {
            try {
                startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                    android.net.Uri.parse("package:$packageName")))
            } catch (e: Exception) {
                // بعض الأجهزة لا تفتح الطلب المباشر — نفتح القائمة العامة
                try {
                    startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
                } catch (_: Exception) {
                    Toast.makeText(this, R.string.battery_settings_open, Toast.LENGTH_SHORT).show()
                }
            }
        }
        findViewById<Button>(R.id.btnStepModel).setOnClickListener {
            openModelPicker()
        }
        findViewById<Button>(R.id.btnStepPair).setOnClickListener {
            startActivity(Intent(this, PairingActivity::class.java))
        }
        findViewById<Button>(R.id.btnFinishSetup).setOnClickListener {
            getSharedPreferences("eiko_prefs", MODE_PRIVATE)
                .edit().putBoolean("setup_done", true).apply()
            Toast.makeText(this, R.string.setup_done, Toast.LENGTH_SHORT).show()
            finish()
        }
    }

    override fun onResume() {
        super.onResume()
        refreshSteps()
    }

    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_MIC_SETUP) refreshSteps()
    }

    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == MainActivity.REQ_WAKE_MODEL) {
            if (resultCode == RESULT_OK && data != null && data.data != null) {
                Thread { unzipWakeModel(data.data!!) }.start()
            }
        }
    }

    /** حالة كل الخطوات الآن */
    private fun refreshSteps() {
        val pm = packageManager
        val accOk = DeviceControlService.connected
        val notifOk = NotificationAccess.enabled(this)
        val micOk = WakeAudioPermission.granted(this)
        val batteryOk = batteryExempted()
        val modelOk = WakeWordService.modelDir(this) != null

        mark(stepAccessibility, findViewById(R.id.btnStepAccessibility), accOk)
        mark(stepNotifications, findViewById(R.id.btnStepNotifications), notifOk)
        mark(stepMicrophone, findViewById(R.id.btnStepMicrophone), micOk)
        mark(stepBattery, findViewById(R.id.btnStepBattery), batteryOk)
        mark(stepModel, findViewById(R.id.btnStepModel), modelOk)
        mark(stepPair, findViewById(R.id.btnStepPair), DeviceControlService.serverOn)

        val all = accOk && notifOk && micOk && batteryOk && modelOk
        setupDoneText.visibility = if (all) View.VISIBLE else View.GONE
    }

    private fun mark(status: TextView, button: Button, done: Boolean) {
        status.text = getString(if (done) R.string.setup_done_step else R.string.state_not_ready)
        status.setTextAppearance(
            if (done) R.style.TextAppearance_Eiko_StatusOk else R.style.TextAppearance_Eiko_StatusWarn
        )
        button.isEnabled = !done
    }

    private fun batteryExempted(): Boolean {
        val pm = getSystemService(android.os.PowerManager::class.java)
        return pm != null && pm.isIgnoringBatteryOptimizations(packageName)
    }

    private fun openModelPicker() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            putExtra(Intent.EXTRA_MIME_TYPES,
                arrayOf("application/zip", "application/x-zip-compressed", "application/octet-stream"))
        }
        @Suppress("DEPRECATION")
        startActivityForResult(Intent.createChooser(intent, getString(R.string.btn_wake_model)),
            MainActivity.REQ_WAKE_MODEL)
    }

    /** نفس فك ضغط النموذج في MainActivity (حماية zip-slip — مسارات نسبية فقط) */
    private fun unzipWakeModel(uri: android.net.Uri) {
        try {
            val outDir = java.io.File(getExternalFilesDir(null) ?: filesDir, "wake-model")
            if (outDir.exists()) outDir.deleteRecursively()
            outDir.mkdirs()
            contentResolver.openInputStream(uri)!!.use { input ->
                java.util.zip.ZipInputStream(input).use { zip ->
                    var entry = zip.nextEntry
                    while (entry != null) {
                        val name = entry.name
                        if (name.contains("..") || name.startsWith("/")) {
                            zip.closeEntry(); entry = zip.nextEntry; continue
                        }
                        val target = java.io.File(outDir, name)
                        if (entry.isDirectory) {
                            target.mkdirs()
                        } else {
                            target.parentFile?.mkdirs()
                            target.outputStream().use { zip.copyTo(it) }
                        }
                        zip.closeEntry()
                        entry = zip.nextEntry
                    }
                }
            }
            normalizeWakeModelDir(outDir)
            runOnUiThread {
                Toast.makeText(this, R.string.wake_model_imported, Toast.LENGTH_LONG).show()
                DeviceControlService.log("كلمة التنبيه: استُورد النموذج ✓")
                refreshSteps()
            }
        } catch (e: Exception) {
            runOnUiThread {
                Toast.makeText(this, R.string.wake_model_failed, Toast.LENGTH_LONG).show()
            }
        }
    }

    private fun normalizeWakeModelDir(root: java.io.File) {
        if (java.io.File(root, "conf").exists()) return
        val children = root.listFiles() ?: return
        if (children.size == 1 && children[0].isDirectory && java.io.File(children[0], "conf").exists()) {
            val inner = children[0]
            inner.listFiles()?.forEach { it.renameTo(java.io.File(root, it.name)) }
            inner.delete()
        }
    }

    companion object {
        private const val REQ_MIC_SETUP = 2002
    }
}
