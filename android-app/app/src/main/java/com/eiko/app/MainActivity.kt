package com.eiko.app

import android.app.Activity
import android.content.Intent
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import kotlin.concurrent.thread

/**
 * الجزء 2 — الشاشة الرئيسية: لوحة حالة Material 3 كاملة (RTL تلقائي + وضع داكن):
 *  - بطاقة خدمة التحكم (إمكانية الوصول) والخادم المحلي — زر تفعيل الخدمة
 *  - بطاقة كلمة التنبيه «يا إيكو» — تفعيل/استيراد نموذج
 *  - بطاقة التقاط الشاشة (الرؤية الاحتياطية)
 *  - بطاقة استثناء البطارية (سامسونج تقتل الخدمات — زر إصلاح مباشر)
 *  - بطاقة الوصول إلى الإشعارات
 *  - بطاقة الإقران (الرمز في شاشة مستقلة، مقنّع افتراضياً — نقرة تكشفه)
 *  - بطاقة الإصدار والتحديثات
 *  - أزرار: دليل الإعداد خطوة بخطوة، السجل، الإعدادات
 * الحالة تتحدث تلقائياً كل 3 ثوان، وأول تشغيل يفتح دليل الإعداد مباشرة.
 */
class MainActivity : AppCompatActivity() {

    private val handler = Handler(Looper.getMainLooper())
    private lateinit var accStatus: TextView
    private lateinit var serverStatus: TextView
    private lateinit var wakeStatus: TextView
    private lateinit var captureStatus: TextView
    private lateinit var batteryStatus: TextView
    private lateinit var notifStatus: TextView
    private lateinit var pairStatus: TextView
    private lateinit var updateStatus: TextView
    private lateinit var logText: TextView
    private lateinit var versionText: TextView

    @Volatile private var checking = false
    @Volatile private var updateChecking = false
    @Volatile private var pingOk = false

    private val refreshLoop: Runnable = object : Runnable {
        override fun run() {
            refresh()
            handler.postDelayed(this, 3000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)

        accStatus = findViewById(R.id.accStatus)
        serverStatus = findViewById(R.id.serverStatus)
        wakeStatus = findViewById(R.id.wakeStatus)
        captureStatus = findViewById(R.id.captureStatus)
        batteryStatus = findViewById(R.id.batteryStatus)
        notifStatus = findViewById(R.id.notifStatus)
        pairStatus = findViewById(R.id.pairStatus)
        updateStatus = findViewById(R.id.updateStatus)
        logText = findViewById(R.id.logText)
        versionText = findViewById(R.id.versionText)

        findViewById<Button>(R.id.btnEnable).setOnClickListener {
            // يفتح قائمة خدمات إمكانية الوصول في الهاتف لتفعيل «إيكو»
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        }

        findViewById<Button>(R.id.btnCapture).setOnClickListener {
            requestScreenCapturePermission()
        }

        // M3 — كلمة التنبيه: تفعيل/إيقاف + استيراد نموذج Vosk
        findViewById<Button>(R.id.btnWake).setOnClickListener { toggleWake() }
        findViewById<Button>(R.id.btnWakeModel).setOnClickListener { importWakeModel() }

        findViewById<Button>(R.id.btnBattery).setOnClickListener { openBatterySettings() }
        findViewById<Button>(R.id.btnNotifications).setOnClickListener {
            startActivity(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS.let { Intent(it) })
        }
        findViewById<Button>(R.id.btnPairing).setOnClickListener {
            startActivity(Intent(this, PairingActivity::class.java))
        }

        // الميزة 3 — فحص جاهزية الأذونات (صفوف خضراء/حمراء + «فعّل الكل»)
        findViewById<Button>(R.id.btnPermissions).setOnClickListener {
            startActivity(Intent(this, PermissionsActivity::class.java))
        }
        findViewById<Button>(R.id.btnUpdate).setOnClickListener { checkForUpdates(true) }
        findViewById<Button>(R.id.btnSetup).setOnClickListener {
            startActivity(Intent(this, SetupActivity::class.java))
        }
        findViewById<Button>(R.id.btnHistory).setOnClickListener {
            startActivity(Intent(this, HistoryActivity::class.java))
        }
        findViewById<Button>(R.id.btnSettings).setOnClickListener {
            startActivity(Intent(this, SettingsActivity::class.java))
        }

        // رقم النسخة المعروض على الشاشة
        versionText.text = getString(R.string.version_label, BuildConfig.VERSION_NAME, BuildConfig.VERSION_CODE)

        // الميزة 2/3 — كل الأذونات التشغيلية دفعة واحدة عند أول فتح:
        // إشعارات (13+) + ميكروفون + جهات الاتصال + الهاتف + الرسائل.
        // الباقي (إمكانية الوصول/النوافذ/البطارية) من شاشة الأذونات.
        requestAllRuntimePermissions()

        // الميزة 1 — أول تشغيل: شاشة الإقران مباشرة (الرمز + أمر Termux الكامل
        // بضغطة نسخ واحدة) ثم دليل الإعداد من زرها الأخير — بلا خطوات يدوية.
        val prefs = getSharedPreferences("eiko_prefs", MODE_PRIVATE)
        if (!prefs.getBoolean("setup_done", false)) {
            startActivity(Intent(this, PairingActivity::class.java))
        }

        // الميزة 5 — خدمة البقاء الأمامية: إشعار دائم + قفل إيقاظ جزئي
        // يحميان وكيل Termux من قتل النظام مع إطفاء الشاشة (Samsung A54)
        if (!KeepAliveService.active) {
            KeepAliveService.requestStart(this)
        }

        // فحص دوري للتحديثات (WorkManager — كل 6 ساعات افتراضياً) + فحص صامت الآن
        UpdateScheduler.schedule(this)
        checkForUpdates(false)

        // الوحدة 1 — زر «تشغيل الوكيل» من إشعار فشل التسليم: افتح Termux وشغّل الوكيل
        if (intent?.getBooleanExtra(TermuxLauncher.EXTRA_START, false) == true) {
            WakeNotifier.cancel(this)
            DeviceControlService.log("تشغيل الوكيل: ${TermuxLauncher.startAgent(this)}")
        }

        refresh()
    }

    /**
     * فحص التحديثات.
     * @param manual true = ضغط المستخدم على الزر (نعرض رسالة النتيجة)
     */
    private fun checkForUpdates(manual: Boolean) {
        if (updateChecking) return
        updateChecking = true
        if (manual) Toast.makeText(this, R.string.update_checking, Toast.LENGTH_SHORT).show()

        UpdateChecker.check(force = manual) { result ->
            handler.post {
                result.onSuccess { info ->
                    updateChecking = false
                    if (info == null) {
                        setUpdateStatus(getString(R.string.state_up_to_date), true)
                        if (manual) Toast.makeText(this, R.string.update_none, Toast.LENGTH_SHORT).show()
                    } else {
                        setUpdateStatus(
                            getString(R.string.state_update_available) + " — " + info.versionName, false)
                        // إشعار «يتوفر تحديث» + فتح الشاشة فوراً إذا الفحص يدوي
                        UpdateNotifier.show(this, info)
                        if (manual) startActivity(UpdateActivity.intent(this, info))
                    }
                }
                result.onFailure {
                    updateChecking = false
                    setUpdateStatus(getString(R.string.update_failed), false)
                    if (manual) Toast.makeText(this, R.string.update_failed, Toast.LENGTH_SHORT).show()
                }
            }
        }
    }

    /** طلب إذن التقاط الشاشة (مرة واحدة): نافذة النظام ← تبدأ ScreenCaptureService */
    private fun requestScreenCapturePermission() {
        val mpm = getSystemService(MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
        @Suppress("DEPRECATION")
        startActivityForResult(mpm.createScreenCaptureIntent(), REQUEST_CAPTURE)
    }

    @Deprecated("الواجهة القديمة تكفي لأن النشاط مبني على Activity لا AppCompatActivity")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        super.onActivityResult(requestCode, resultCode, data)
        when (requestCode) {
            REQUEST_CAPTURE -> {
                if (resultCode == RESULT_OK && data != null) {
                    ScreenCaptureService.requestStart(this, resultCode, data)
                    Toast.makeText(this, "بدأت خدمة التقاط الشاشة — جارية التهيئة", Toast.LENGTH_SHORT).show()
                    DeviceControlService.log("وافق المستخدم على إذن التقاط الشاشة")
                } else {
                    Toast.makeText(this, "بدون إذن الالتقاط سيبقى إيكو على شجرة العناصر فقط", Toast.LENGTH_SHORT).show()
                }
            }
            REQ_WAKE_MODEL -> {
                if (resultCode == RESULT_OK && data != null && data.data != null) {
                    Thread { unzipWakeModel(data.data!!) }.start()
                }
            }
        }
    }

    override fun onResume() {
        super.onResume()
        handler.post(refreshLoop)
    }

    override fun onPause() {
        super.onPause()
        handler.removeCallbacks(refreshLoop)
    }

    /** تحديث كل بطاقات اللوحة: البوابات المحلية فوراً + ping الخادم في خيط */
    private fun refresh() {
        // البطاقات المحلية — بلا شبكة
        setCard(accStatus, DeviceControlService.connected,
            getString(R.string.state_on), getString(R.string.state_off))
        setCard(wakeStatus,
            WakeWordService.active,
            if (WakeWordService.modelDir(this) == null)
                getString(R.string.state_not_ready) + " — " + getString(R.string.wake_model_missing)
            else
                getString(R.string.state_on),
            if (WakeWordService.isEnabled(this)) getString(R.string.state_off)
            else getString(R.string.state_not_ready))
        setCard(captureStatus, ScreenCaptureService.active,
            getString(R.string.state_ready), getString(R.string.state_not_ready))
        setCard(batteryStatus, batteryExempted(),
            getString(R.string.state_exception), getString(R.string.state_no_exception))
        setCard(notifStatus, NotificationAccess.enabled(this),
            getString(R.string.state_granted), getString(R.string.state_not_granted))
        val logs = DeviceControlService.getLogs()
        logText.text = if (logs.isEmpty()) {
            getString(R.string.no_logs)
        } else {
            logs.takeLast(8).joinToString("\n")
        }

        // الخادم والإقران — ping موثق في خيط (الرمز عبر بوابة المصادقة أيضاً)
        if (checking) return
        checking = true
        thread {
            var ok = false
            var authMismatch = false
            var conn: HttpURLConnection? = null
            try {
                conn = URL("http://127.0.0.1:8080/ping").openConnection() as HttpURLConnection
                conn.connectTimeout = 1500
                conn.readTimeout = 1500
                // الوحدة 0: فحص الحالة من داخل التطبيق نفسه يمر عبر بوابة الرمز أيضاً
                conn.setRequestProperty(AuthToken.HEADER, AuthToken.get(this))
                val code = conn.responseCode
                if (code == 200) {
                    val body = conn.inputStream.bufferedReader().readText()
                    val obj = JSONObject(body)
                    ok = obj.optBoolean("service", false)
                } else if (code == 401) {
                    authMismatch = true
                }
            } catch (e: Exception) {
                // الخادم غير متاح — سيعرض الوضع متوقف
            } finally {
                // إصلاح تسريب اتصال: disconnect() في كل المسارات (كان غائباً عند الخطأ)
                conn?.disconnect()
            }
            pingOk = ok
            val finalOk = ok
            val finalAuth = authMismatch
            handler.post {
                checking = false
                if (finalAuth) {
                    serverStatus.text = getString(R.string.token_mismatch)
                    serverStatus.setTextAppearance(R.style.TextAppearance_Eiko_StatusBad)
                    pairStatus.text = getString(R.string.token_mismatch)
                    pairStatus.setTextAppearance(R.style.TextAppearance_Eiko_StatusBad)
                } else {
                    setCard(serverStatus, finalOk,
                        getString(R.string.state_ready), getString(R.string.state_off))
                    setCard(pairStatus, finalOk,
                        getString(R.string.state_paired), getString(R.string.state_not_paired))
                }
            }
        }
    }

    private fun setCard(view: TextView, ok: Boolean, okText: String, badText: String) {
        view.text = if (ok) okText else badText
        view.setTextAppearance(
            if (ok) R.style.TextAppearance_Eiko_StatusOk else R.style.TextAppearance_Eiko_StatusBad
        )
    }

    private fun setUpdateStatus(text: String, ok: Boolean) {
        updateStatus.text = text
        updateStatus.setTextAppearance(
            if (ok) R.style.TextAppearance_Eiko_StatusOk else R.style.TextAppearance_Eiko_StatusWarn
        )
    }

    /** هل استثنى المستخدم إيكو من قتل البطارية؟ (سامسونج Galaxy A54) */
    private fun batteryExempted(): Boolean {
        val pm = getSystemService(PowerManager::class.java)
        return pm != null && pm.isIgnoringBatteryOptimizations(packageName)
    }

    /** فتح إعدادات استثناء البطارية — القائمة العامة بلا صلاحيات إضافية */
    private fun openBatterySettings() {
        try {
            startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                android.net.Uri.parse("package:$packageName")))
        } catch (e: Exception) {
            try {
                startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            } catch (_: Exception) {
                Toast.makeText(this, R.string.battery_settings_open, Toast.LENGTH_SHORT).show()
            }
        }
    }

    /**
     * M3 — تفعيل/إيقاف خدمة كلمة التنبيه «يا إيكو».
     * تتطلب صلاحية الميكروفون — يطلبها النظام مرة واحدة فقط.
     */
    private fun toggleWake() {
        if (WakeWordService.active) {
            WakeWordService.requestStop(this)
            Toast.makeText(this, R.string.wake_stopped, Toast.LENGTH_SHORT).show()
            return
        }
        if (!WakeAudioPermission.granted(this)) {
            requestPermissions(arrayOf(android.Manifest.permission.RECORD_AUDIO), REQ_MIC)
            Toast.makeText(this, R.string.wake_permission_needed, Toast.LENGTH_SHORT).show()
            return
        }
        if (WakeWordService.modelDir(this) == null) {
            Toast.makeText(this, R.string.wake_model_missing, Toast.LENGTH_LONG).show()
            return
        }
        WakeWordService.setEnabled(this, true)
        try {
            WakeWordService.requestStart(this)
            Toast.makeText(this, R.string.wake_started, Toast.LENGTH_SHORT).show()
        } catch (e: Exception) {
            Toast.makeText(this, R.string.wake_start_failed, Toast.LENGTH_LONG).show()
        }
    }

    // الميزة 2 — طلب كل الأذونات التشغيلية مرة واحدة عند أول فتح (شاشة الأذونات
    // تعرض الباقي): الميكروفون مطلوب لكلمة التنبيه، جهات الاتصال لأوامر الاتصال
    // والواتساب، الهاتف للمكالمة المباشرة، الرسائل لأوامر الرسائل.
    private fun requestAllRuntimePermissions() {
        val wanted = mutableListOf(
            android.Manifest.permission.RECORD_AUDIO,
            android.Manifest.permission.READ_CONTACTS,
            android.Manifest.permission.CALL_PHONE,
            android.Manifest.permission.SEND_SMS
        )
        if (Build.VERSION.SDK_INT >= 33) {
            wanted.add(android.Manifest.permission.POST_NOTIFICATIONS)
        }
        val missing = wanted.filter {
            checkSelfPermission(it) != android.content.pm.PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.toTypedArray(), REQ_ALL_PERMS)
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_MIC && grantResults.firstOrNull() ==
                android.content.pm.PackageManager.PERMISSION_GRANTED &&
            WakeWordService.modelDir(this) != null) {
            try {
                WakeWordService.setEnabled(this, true)
                WakeWordService.requestStart(this)
                Toast.makeText(this, R.string.wake_started, Toast.LENGTH_SHORT).show()
            } catch (e: Exception) {
                Toast.makeText(this, R.string.wake_start_failed, Toast.LENGTH_LONG).show()
            }
        }
    }

    /**
     * M3 — استيراد نموذج Vosk (ملف ZIP): يُفك إلى wake-model بجوار ملفات التطبيق.
     * مثال: vosk-model-small-en-us-0.15.zip من alphacephei.com/vosk/models
     */
    private fun importWakeModel() {
        val intent = Intent(Intent.ACTION_OPEN_DOCUMENT).apply {
            addCategory(Intent.CATEGORY_OPENABLE)
            type = "*/*"
            putExtra(Intent.EXTRA_MIME_TYPES, arrayOf("application/zip", "application/x-zip-compressed", "application/octet-stream"))
        }
        @Suppress("DEPRECATION")
        startActivityForResult(Intent.createChooser(intent, getString(R.string.btn_wake_model)), REQ_WAKE_MODEL)
    }

    /** فك ضغط نموذج كلمة التنبيه (حماية من zip-slip — مسارات نسبية فقط) */
    private fun unzipWakeModel(uri: android.net.Uri) {
        try {
            val outDir = File(getExternalFilesDir(null) ?: filesDir, "wake-model")
            if (outDir.exists()) outDir.deleteRecursively()
            outDir.mkdirs()
            contentResolver.openInputStream(uri)!!.use { input ->
                java.util.zip.ZipInputStream(input).use { zip ->
                    var entry = zip.nextEntry
                    while (entry != null) {
                        val name = entry.name
                        if (name.contains("..") || name.startsWith("/")) { zip.closeEntry(); entry = zip.nextEntry; continue }
                        val target = File(outDir, name)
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
            // بعض الأرشيفات تحوّل نموذجاً بداخل مجلد واحد — نرفعه للسطح
            normalizeWakeModelDir(outDir)
            handler.post {
                Toast.makeText(this, R.string.wake_model_imported, Toast.LENGTH_LONG).show()
                DeviceControlService.log("كلمة التنبيه: استُورد النموذج ✓")
            }
        } catch (e: Exception) {
            handler.post {
                Toast.makeText(this, R.string.wake_model_failed, Toast.LENGTH_LONG).show()
                DeviceControlService.log("كلمة التنبيه: فشل استيراد النموذج — ${e.message}")
            }
        }
    }

    /** إن كان النموذج داخل مجلد فرعي واحد (vosk-model-small-…/…) نرفع محتواه سطحاً */
    private fun normalizeWakeModelDir(root: File) {
        if (File(root, "conf").exists()) return
        val children = root.listFiles() ?: return
        if (children.size == 1 && children[0].isDirectory && File(children[0], "conf").exists()) {
            val inner = children[0]
            inner.listFiles()?.forEach { it.renameTo(File(root, it.name)) }
            inner.delete()
        }
    }

    companion object {
        const val REQUEST_CAPTURE = 1001
        const val REQ_MIC = 1002
        const val REQ_WAKE_MODEL = 1003
        const val REQ_CONTACTS = 1004   // الجزء 4 — READ_CONTACTS
        const val REQ_ALL_PERMS = 1005  // الميزة 2 — كل الأذونات دفعة واحدة
    }
}
