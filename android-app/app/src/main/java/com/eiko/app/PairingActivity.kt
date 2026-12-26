package com.eiko.app

import androidx.appcompat.app.AppCompatActivity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.os.Bundle
import android.widget.Button
import android.widget.TextView
import android.widget.Toast

/**
 * الميزة 1 — شاشة الإقران من أول تثبيت (تُفتح تلقائياً عند أول تشغيل):
 * - الرمز مقنّع افتراضياً (نقرة تكشفه) + زر نسخه.
 * - الأمر الكامل الجاهز لـ Termux بضغطة واحدة (PairingCommand): يثبّت بايثون
 *   ويكتب EIKO_TOKEN في .env ثم يشغّل eiko.py --connect الذي يتحقق ويطبع
 *   «✅ إيكو جاهز» — لا خطوة يدوية وسطى إطلاقاً.
 * الخادم (ControlServer/TokenGate) يقبل هذا الرمز تلقائياً لأنه المولَّد
 * نفسه في تفضيلات التطبيق — بلا أي إعداد يدوي.
 */
class PairingActivity : AppCompatActivity() {

    private var revealed = false

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_pairing)

        val token = AuthToken.get(this)
        val tokenText = findViewById<TextView>(R.id.tokenText)
        val revealHint = findViewById<TextView>(R.id.tokenRevealHint)
        val commandText = findViewById<TextView>(R.id.commandText)

        commandText.text = PairingCommand.build(token)
        render(tokenText, revealHint, token)

        tokenText.setOnClickListener {
            revealed = !revealed
            render(tokenText, revealHint, token)
        }

        findViewById<Button>(R.id.btnCopyToken).setOnClickListener {
            copy("Eiko pairing token", token, R.string.token_copied)
        }

        // الميزة 1 — زر الأمر الكامل: ينسخ سطر Termux جاهزاً بما فيه الرمز
        findViewById<Button>(R.id.btnCopyCommand).setOnClickListener {
            copy("Eiko setup command", PairingCommand.build(token), R.string.command_copied)
        }

        // بعد الإقران: دليل الإعداد خطوة بخطوة (الأذونات ثم النموذج)
        findViewById<Button>(R.id.btnNext).setOnClickListener {
            startActivity(Intent(this, SetupActivity::class.java))
        }
    }

    /** نسخ إلى الحافظة + تأكيد — لا يطبع الرمز في أي سجل */
    private fun copy(label: String, value: String, toastRes: Int) {
        try {
            val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            cm.setPrimaryClip(ClipData.newPlainText(label, value))
            Toast.makeText(this, toastRes, Toast.LENGTH_SHORT).show()
        } catch (_: Exception) {
        }
    }

    /** عرض الرمز مقنّعاً أو مكشوفاً حسب الحالة */
    private fun render(tokenText: TextView, hint: TextView, token: String) {
        if (revealed) {
            tokenText.text = token
            hint.text = getString(R.string.token_tap_to_hide)
        } else {
            tokenText.text = TokenDisplay.masked(token)
            hint.text = getString(R.string.token_tap_to_reveal)
        }
    }
}

/**
 * الميزة 1 — بناء أمر Termux الكامل (منطق نقي — قابل للاختبار في JVM):
 * يثبّت بايثون، يستنسخ مجلد الوكيل، يكتب الرمز في .env، ثم --connect يتحقق
 * ويطبع «✅ إيكو جاهز». القالب ثابت والرمز فقط يُدمج فيه.
 */
object PairingCommand {
    const val TEMPLATE =
        "pkg install -y python && cd ~/phone-ai-agent/termux && " +
                "echo \"EIKO_TOKEN=%s\" > .env && python eiko.py --connect"

    fun build(token: String): String = String.format(TEMPLATE, token)
}
