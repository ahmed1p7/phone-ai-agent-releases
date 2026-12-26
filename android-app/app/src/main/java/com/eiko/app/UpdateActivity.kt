package com.eiko.app

import androidx.appcompat.app.AppCompatActivity
import android.app.DownloadManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.view.View
import android.widget.Button
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import java.io.File

/**
 * شاشة التحديث: تعرض تفاصيل الإصدار الجديد وتحمّله ثم تفتح مثبت الحزم.
 * زر التحميل يبدأ التنزيل فوراً، وعند اكتمال التنزيل يفتح التطبيق مثبتاً.
 */
class UpdateActivity : AppCompatActivity() {

    private val handler = Handler(Looper.getMainLooper())

    private lateinit var versionText: TextView
    private lateinit var notesText: TextView
    private lateinit var btnDownload: Button
    private lateinit var btnLater: Button
    private lateinit var progressBar: ProgressBar
    private lateinit var progressText: TextView

    private var info: UpdateInfo? = null
    private var downloadId = -1L
    private var targetFile: File? = null
    private var receiverRegistered = false
    private var pendingInstall = false

    private val downloadReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val id = intent.getLongExtra(DownloadManager.EXTRA_DOWNLOAD_ID, -1L)
            if (id != downloadId) return
            when (queryStatus(id)) {
                DownloadManager.STATUS_SUCCESSFUL -> {
                    handler.removeCallbacks(progressPoll)
                    onDownloadComplete()
                }
                DownloadManager.STATUS_FAILED -> {
                    handler.removeCallbacks(progressPoll)
                    onDownloadFailed()
                }
            }
        }
    }

    private val progressPoll = object : Runnable {
        override fun run() {
            if (downloadId == -1L) return
            val dm = getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
            try {
                dm.query(DownloadManager.Query().setFilterById(downloadId)).use { c ->
                    if (c.moveToFirst()) {
                        val total = c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_TOTAL_SIZE_BYTES))
                        val done = c.getLong(c.getColumnIndexOrThrow(DownloadManager.COLUMN_BYTES_DOWNLOADED_SO_FAR))
                        val status = c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS))
                        if (total > 0) {
                            val pct = (done * 100 / total).toInt()
                            progressBar.progress = pct
                            progressText.text = getString(R.string.download_progress, pct)
                        }
                        if (status == DownloadManager.STATUS_SUCCESSFUL) {
                            handler.removeCallbacks(this)
                            onDownloadComplete()
                            return
                        }
                        if (status == DownloadManager.STATUS_FAILED) {
                            handler.removeCallbacks(this)
                            onDownloadFailed()
                            return
                        }
                    }
                }
            } catch (e: Exception) {
                // تجاهل — سيعاد المحاولة
            }
            handler.postDelayed(this, 700)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_update)

        versionText = findViewById(R.id.updateVersion)
        notesText = findViewById(R.id.updateNotes)
        btnDownload = findViewById(R.id.btnDownload)
        btnLater = findViewById(R.id.btnLater)
        progressBar = findViewById(R.id.progressBar)
        progressText = findViewById(R.id.progressText)

        btnDownload.setOnClickListener { startDownload() }
        btnLater.setOnClickListener { finish() }

        val incoming = readInfo(intent)
        if (incoming == null) {
            // وصلنا بدون بيانات → نفحص القناة مباشرة
            versionText.text = getString(R.string.update_checking)
            btnDownload.isEnabled = false
            UpdateChecker.check(force = true) { result ->
                handler.post {
                    result.onSuccess { found ->
                        if (found == null) {
                            toast(getString(R.string.update_none))
                            finish()
                        } else {
                            info = found
                            fill(found)
                            btnDownload.isEnabled = true
                        }
                    }
                    result.onFailure {
                        toast(getString(R.string.update_failed))
                        finish()
                    }
                }
            }
        } else {
            info = incoming
            fill(incoming)
        }
    }

    private fun fill(i: UpdateInfo) {
        versionText.text = getString(R.string.update_screen_version, i.versionName, i.versionCode)
        val notes = i.notes.ifEmpty { getString(R.string.update_no_notes) }
        notesText.text = notes
    }

    /** يبدأ تنزيل ملف الـ APK */
    private fun startDownload() {
        val i = info ?: return
        if (downloadId != -1L) return

        val dm = getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
        val dir = getExternalFilesDir(Environment.DIRECTORY_DOWNLOADS) ?: filesDir
        if (!dir.exists()) dir.mkdirs()
        val file = File(dir, UpdateConfig.apkFileName(i.versionName))
        if (file.exists()) file.delete()
        targetFile = file

        try {
            val request = DownloadManager.Request(Uri.parse(i.apkUrl))
                .setTitle(getString(R.string.download_title, i.versionName))
                .setDescription(getString(R.string.download_desc))
                .setNotificationVisibility(DownloadManager.Request.VISIBILITY_VISIBLE_NOTIFY_COMPLETED)
                .setDestinationInExternalFilesDir(this, Environment.DIRECTORY_DOWNLOADS, file.name)
                .setAllowedOverMetered(true)
                .setAllowedOverRoaming(true)
            downloadId = dm.enqueue(request)
        } catch (e: Exception) {
            toast(getString(R.string.download_failed))
            return
        }

        btnDownload.isEnabled = false
        progressBar.visibility = View.VISIBLE
        progressText.visibility = View.VISIBLE
        progressText.text = getString(R.string.download_desc)

        // ملاحظة: RECEIVER_EXPORTED لأن إشعار اكتمال التنزيل يصدر من تطبيق النظام
        // (مزوّد التنزيلات) وهو UID مختلف — ومع ذلك نتحقق من رقم التنزيل وحالته
        // قبل أي إجراء، فلا يمكن التلاعب به من تطبيق آخر.
        ContextCompat.registerReceiver(
            this, downloadReceiver,
            IntentFilter(DownloadManager.ACTION_DOWNLOAD_COMPLETE),
            ContextCompat.RECEIVER_EXPORTED
        )
        receiverRegistered = true
        handler.post(progressPoll)
    }

    private fun queryStatus(id: Long): Int {
        val dm = getSystemService(Context.DOWNLOAD_SERVICE) as DownloadManager
        return try {
            dm.query(DownloadManager.Query().setFilterById(id)).use { c ->
                if (c.moveToFirst()) c.getInt(c.getColumnIndexOrThrow(DownloadManager.COLUMN_STATUS))
                else DownloadManager.STATUS_FAILED
            }
        } catch (e: Exception) {
            DownloadManager.STATUS_FAILED
        }
    }

    private fun onDownloadComplete() {
        progressBar.progress = 100
        progressText.text = getString(R.string.download_done)
        toast(getString(R.string.download_done))
        verifyThenInstall()
    }

    /**
     * الوحدة 0 — التحقق من بصمة الملف قبل فتح مثبت الحزم:
     * 1) لا بصمة في البيان → رفض التثبيت احتياطاً (لا نثبّت ملفاً غير متحقق منه).
     * 2) بصمة موجودة ولا تطابق الملف → رفض وحذف الملف (تلاعب/انقطاع تحميل).
     * 3) مطابقة → نكمل إلى المثبت.
     */
    private fun verifyThenInstall() {
        val file = targetFile
        val expected = info?.sha256 ?: ""
        if (file == null || !file.exists() || file.length() == 0L) {
            toast(getString(R.string.download_failed))
            return
        }

        progressText.text = getString(R.string.verifying_sha)
        if (expected.isBlank()) {
            DeviceControlService.log("رفض التثبيت: البيان بلا بصمة SHA-256 (${file.name})")
            file.delete()
            progressText.text = getString(R.string.sha_missing)
            toast(getString(R.string.sha_missing))
            btnDownload.isEnabled = true
            return
        }

        val actual = sha256OfFile(file)
        if (!UpdateVerify.isMatch(expected, actual)) {
            DeviceControlService.log(
                "رفض التثبيت: بصمة غير مطابقة (متوقع=${expected.take(16)}… فعلي=${actual.take(16)}…)"
            )
            file.delete()
            progressText.text = getString(R.string.sha_mismatch)
            toast(getString(R.string.sha_mismatch))
            btnDownload.isEnabled = true
            btnDownload.text = getString(R.string.update_btn_download)
            return
        }

        DeviceControlService.log("بصمة SHA-256 مطابقة — الملف سليم (${file.name})")
        progressText.text = getString(R.string.sha_ok)
        promptInstall()
    }

    /** حساب بصمة SHA-256 لملف — المنطق النقي في UpdateVerify (قابل لاختبار الوحدات) */
    private fun sha256OfFile(file: File): String = UpdateVerify.sha256(file)

    private fun onDownloadFailed() {
        progressText.text = getString(R.string.download_failed)
        btnDownload.isEnabled = true
        btnDownload.text = getString(R.string.update_btn_download)
    }

    /** يفتح مثبت الحزم على ملف الـ APK المحمّل */
    private fun promptInstall() {
        val file = targetFile ?: return
        if (!file.exists() || file.length() == 0L) {
            toast(getString(R.string.download_failed))
            return
        }

        // أندرويد 8+ يحتاج إذن «تثبيت من مصدر غير معروف»
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
            pendingInstall = true
            toast(getString(R.string.install_permission_needed))
            try {
                startActivity(
                    Intent(
                        Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                        Uri.parse("package:" + packageName)
                    )
                )
            } catch (e: Exception) {
                // لا يوجد شاشة إعدادات — نكمل بالمحاولة
            }
            return
        }

        pendingInstall = false
        val uri = FileProvider.getUriForFile(this, packageName + ".fileprovider", file)
        val install = Intent(Intent.ACTION_VIEW).apply {
            setDataAndType(uri, "application/vnd.android.package-archive")
            addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        }
        try {
            startActivity(install)
        } catch (e: Exception) {
            toast(getString(R.string.install_failed))
        }
    }

    override fun onResume() {
        super.onResume()
        // رجع المستخدم من إعدادات أذونات التثبيت
        if (pendingInstall && Build.VERSION.SDK_INT >= Build.VERSION_CODES.O &&
            packageManager.canRequestPackageInstalls()
        ) {
            promptInstall()
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        handler.removeCallbacks(progressPoll)
        if (receiverRegistered) {
            try {
                unregisterReceiver(downloadReceiver)
            } catch (e: Exception) {
                // تم إزالته مسبقاً
            }
            receiverRegistered = false
        }
    }

    private fun readInfo(i: Intent): UpdateInfo? {
        val url = i.getStringExtra(EXTRA_APK_URL) ?: return null
        return UpdateInfo(
            versionName = i.getStringExtra(EXTRA_VERSION_NAME) ?: "",
            versionCode = i.getIntExtra(EXTRA_VERSION_CODE, 0),
            notes = i.getStringExtra(EXTRA_NOTES) ?: "",
            apkUrl = url,
            apkSize = i.getLongExtra(EXTRA_APK_SIZE, 0L),
            releaseUrl = i.getStringExtra(EXTRA_RELEASE_URL) ?: "",
            sha256 = i.getStringExtra(EXTRA_APK_SHA256) ?: ""
        )
    }

    private fun toast(msg: String) = Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()

    companion object {
        const val EXTRA_VERSION_NAME = "version_name"
        const val EXTRA_VERSION_CODE = "version_code"
        const val EXTRA_NOTES = "notes"
        const val EXTRA_APK_URL = "apk_url"
        const val EXTRA_APK_SIZE = "apk_size"
        const val EXTRA_RELEASE_URL = "release_url"
        const val EXTRA_APK_SHA256 = "apk_sha256"

        /** ينشئ Intent لشاشة التحديث يحمل بيانات الإصدار */
        fun intent(context: Context, info: UpdateInfo): Intent =
            Intent(context, UpdateActivity::class.java).apply {
                putExtra(EXTRA_VERSION_NAME, info.versionName)
                putExtra(EXTRA_VERSION_CODE, info.versionCode)
                putExtra(EXTRA_NOTES, info.notes)
                putExtra(EXTRA_APK_URL, info.apkUrl)
                putExtra(EXTRA_APK_SIZE, info.apkSize)
                putExtra(EXTRA_RELEASE_URL, info.releaseUrl)
                putExtra(EXTRA_APK_SHA256, info.sha256)
            }
    }
}
