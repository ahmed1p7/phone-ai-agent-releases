package com.eiko.app

import androidx.appcompat.app.AppCompatActivity
import android.os.Bundle
import android.widget.TextView

/**
 * الجزء 2 — شاشة السجل: آخر 200 عملية من خدمة التحكم
 * (إجراءات، نتائج، أخطاء، حالات الخدمات) — تُقرأ من ذاكرة الخدمة مباشرة،
 * بلا أي كتابة ملف ولا خروج من الهاتف. التحديث عند كل فتح للشاشة.
 */
class HistoryActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_history)
        val view = findViewById<TextView>(R.id.historyText)
        val logs = DeviceControlService.getLogs()
        view.text = if (logs.isEmpty()) {
            getString(R.string.history_empty)
        } else {
            logs.joinToString("\n")
        }
    }
}
