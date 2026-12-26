package com.eiko.app

import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.view.Gravity
import android.view.ViewGroup
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.ContextCompat

/**
 * الميزة 3 — شاشة فحص جاهزية الأذونات:
 * صفوف خضراء (ممنوحة ✓) وحمراء (منقوصة) لكل صلاحية يحتاجها إيكو، وزر
 * «فعّل الكل» يطلب الأذونات التشغيلية دفعة واحدة ثم يفتح أول إعداد خاص
 * ناقص (إمكانية الوصول ← النوافذ العلوية ← البطارية ← الإشعارات) واحداً
 * واحداً — لا يمكن أتمتة هذه الأربع (قيود أندرويد 14) فالزر يوصلك إليها
 * بأقل ضغطات ممكنة، والصفوف تتحول أخضر عند كل عودة (onResume).
 *
 * الأذونات الحرجة (إمكانية الوصول + الميكروفون) لا يعمل وكيل إيكو بدونهما:
 * الخادم نفسه يبدأ من خدمة إمكانية الوصول (بلاها لا خادم أصلاً) وكلمة
 * التنبيه تحتاج الميكروفون — لذلك تُعلَّم «حرجة» وتظهر أولاً.
 */
class PermissionsActivity : AppCompatActivity() {

    /** صف واحد في شاشة الأذونات: عنوان + فاحص حالة + مُفتح الإعداد */
    private class PermRow(
        val titleRes: Int,
        val critical: Boolean,
        val isGranted: () -> Boolean,
        val open: () -> Unit
    )

    private lateinit var rows: List<PermRow>
    private lateinit var statusViews: List<TextView>
    private lateinit var overall: TextView

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_permissions)

        rows = buildRows()
        statusViews = ArrayList()
        overall = findViewById(R.id.overallStatus)

        buildUi()

        findViewById<Button>(R.id.btnEnableAll).setOnClickListener { enableAll() }
        findViewById<Button>(R.id.btnDone).setOnClickListener { finish() }

        refresh()
    }

    /** تعريف الصفوف بالترتيب: الحرجتان أولاً ثم الباقي */
    private fun buildRows(): List<PermRow> = listOf(
        PermRow(R.string.perm_accessibility, critical = true,
            isGranted = { DeviceControlService.connected },
            open = { openAccessibility() }),
        PermRow(R.string.perm_microphone, critical = true,
            isGranted = { granted(Manifest.permission.RECORD_AUDIO) },
            open = { requestRuntime() }),
        PermRow(R.string.perm_contacts, critical = false,
            isGranted = { granted(Manifest.permission.READ_CONTACTS) },
            open = { requestRuntime() }),
        PermRow(R.string.perm_phone, critical = false,
            isGranted = { granted(Manifest.permission.CALL_PHONE) },
            open = { requestRuntime() }),
        PermRow(R.string.perm_sms, critical = false,
            isGranted = { granted(Manifest.permission.SEND_SMS) },
            open = { requestRuntime() }),
        PermRow(R.string.perm_overlay, critical = false,
            isGranted = { Settings.canDrawOverlays(this) },
            open = { openOverlay() }),
        PermRow(R.string.perm_battery, critical = false,
            isGranted = { batteryExempted() },
            open = { openBattery() }),
        PermRow(R.string.perm_notifications, critical = false,
            isGranted = { granted(Manifest.permission.POST_NOTIFICATIONS) },
            open = { requestRuntime() })
    )

    /** بناء الصفوف برمجياً — عنوان + حالة + زر تفعيل لكل بند */
    private fun buildUi() {
        val list = findViewById<LinearLayout>(R.id.permsList)
        list.removeAllViews()
        statusViews = ArrayList()
        for (row in rows) {
            val title = TextView(this).apply {
                text = getString(row.titleRes)
                textSize = 15f
                setPadding(0, 24, 0, 2)
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
            }
            val status = TextView(this).apply {
                textSize = 14f
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                statusViews.add(this)
            }
            val btn = Button(this, null, 0).apply {
                setText(R.string.btn_open_permission)
                setOnClickListener { row.open() }
                layoutParams = LinearLayout.LayoutParams(
                    ViewGroup.LayoutParams.WRAP_CONTENT, ViewGroup.LayoutParams.WRAP_CONTENT)
                gravity = Gravity.END
                setPadding(0, 2, 0, 6)
            }
            list.addView(title)
            list.addView(status)
            list.addView(btn)
            // صف حرجة؟ نخزّن العلم في وسم العرض لاستخدام التحديث
            title.tag = if (row.critical) "critical" else "normal"
        }
    }

    /** تحديث كل الصفوف أخضر/أحمر + الخلاصة العامة */
    private fun refresh() {
        var criticalMissing = false
        for (i in rowViews()) {
            val row = rows[i]
            val ok = try { row.isGranted() } catch (_: Exception) { false }
            val status = statusViews[i]
            if (ok) {
                status.text = getString(R.string.state_granted)
                status.setTextAppearance(R.style.TextAppearance_Eiko_StatusOk)
            } else {
                status.text = if (row.critical)
                    getString(R.string.state_not_granted) + " — حرجة"
                else
                    getString(R.string.state_not_granted)
                status.setTextAppearance(R.style.TextAppearance_Eiko_StatusBad)
                if (row.critical) criticalMissing = true
            }
        }
        overall.text = getString(if (criticalMissing)
            R.string.permissions_not_ready else R.string.permissions_ready)
        overall.setTextAppearance(
            if (criticalMissing) R.style.TextAppearance_Eiko_StatusBad
            else R.style.TextAppearance_Eiko_StatusOk)
    }

    private fun rowViews(): IntRange = rows.indices

    /** «فعّل الكل»: الأذونات التشغيلية دفعة واحدة ثم أول إعداد خاص ناقص */
    private fun enableAll() {
        requestRuntime()
        // أول إعداد خاص ناقص — بالترتيب: إمكانية الوصول ثم النوافذ ثم البطارية
        for (i in rowViews()) {
            val row = rows[i]
            val ok = try { row.isGranted() } catch (_: Exception) { false }
            if (!ok && (i == 0 || i == 5 || i == 6)) {
                row.open()
                Toast.makeText(this, R.string.permissions_subtitle, Toast.LENGTH_LONG).show()
                return
            }
        }
        refresh()
    }

    /** طلب كل الأذونات التشغيلية الناقصة بنداء واحد */
    private fun requestRuntime() {
        val wanted = mutableListOf(
            Manifest.permission.RECORD_AUDIO,
            Manifest.permission.READ_CONTACTS,
            Manifest.permission.CALL_PHONE,
            Manifest.permission.SEND_SMS
        )
        if (Build.VERSION.SDK_INT >= 33) {
            wanted.add(Manifest.permission.POST_NOTIFICATIONS)
        }
        val missing = wanted.filter {
            ContextCompat.checkSelfPermission(this, it) != PackageManager.PERMISSION_GRANTED
        }
        if (missing.isNotEmpty()) {
            requestPermissions(missing.toTypedArray(), REQ_ALL)
        }
    }

    private fun openAccessibility() {
        try {
            startActivity(Intent(Settings.ACTION_ACCESSIBILITY_SETTINGS))
        } catch (_: Exception) {
        }
    }

    private fun openOverlay() {
        try {
            startActivity(Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION,
                Uri.parse("package:$packageName")))
        } catch (_: Exception) {
        }
    }

    private fun openBattery() {
        try {
            startActivity(Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS,
                Uri.parse("package:$packageName")))
        } catch (_: Exception) {
            try {
                startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
            } catch (_: Exception) {
            }
        }
    }

    private fun batteryExempted(): Boolean {
        val pm = getSystemService(PowerManager::class.java) ?: return false
        return pm.isIgnoringBatteryOptimizations(packageName)
    }

    private fun granted(permission: String): Boolean =
        ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED

    override fun onResume() {
        super.onResume()
        refresh()  // العودة من الإعدادات → الصفوف تتحول أخضر تلقائياً
    }

    override fun onRequestPermissionsResult(
        requestCode: Int, permissions: Array<out String>, grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_ALL) refresh()
    }

    companion object {
        const val REQ_ALL = 2001
    }
}
