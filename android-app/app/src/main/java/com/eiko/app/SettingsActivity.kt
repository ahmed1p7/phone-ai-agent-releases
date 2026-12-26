package com.eiko.app

import androidx.appcompat.app.AppCompatActivity
import android.os.Bundle
import android.widget.TextView
import com.google.android.material.slider.Slider
import kotlin.math.roundToInt

/**
 * الجزء 2 — شاشة الإعدادات:
 * - حساسية كلمة التنبيه (حد السكون RMS): نفس القيمة التي تقرأها الخدمة
 *   من WakeWordService.silenceRms — أو المعايرة الذكية من Termux.
 * - فاصل فحص التحديثات (ساعات): يخزَّن ويعيد جدولة WorkManager فوراً.
 * - إعدادات الوكيل (التأكيدات/المحروسة/الأسماء البديلة) تُوضَّح بأنها
 *   في termux/config.json — لا نكررها هنا حتى لا تنفصل الحقيقة عن الأمان.
 */
class SettingsActivity : AppCompatActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_settings)

        val sensitivityValue = findViewById<TextView>(R.id.wakeSensitivityValue)
        val sensitivitySlider = findViewById<Slider>(R.id.sliderWakeSensitivity)
        val frequencyValue = findViewById<TextView>(R.id.updateFrequencyValue)
        val frequencySlider = findViewById<Slider>(R.id.sliderUpdateFrequency)

        // القيم الحالية — مقرّبة لخطوة المنزلق (قيمة معايَرة كسرية قد تهوي الخدمة)
        val currentSensitivity = WakeWordService.silenceRms(this).toFloat()
        val snapped = snapToStep(currentSensitivity, 250f, 3000f, 50f)
        sensitivitySlider.value = snapped
        sensitivityValue.text = getString(R.string.settings_wake_sensitivity) + ": " +
                snapped.toInt()

        val hours = UpdateScheduler.intervalHours(this)
        val hoursF = hours.toFloat().coerceIn(
            UpdateConfig.MIN_INTERVAL_HOURS.toFloat(), UpdateConfig.MAX_INTERVAL_HOURS.toFloat())
        frequencySlider.value = hoursF
        frequencyValue.text = hoursF.toInt().toString() + "h"

        // التغييرات تُحفظ فوراً — الحساسية عبر دالة الخدمة نفسها (مفتاح واحد مضمون)
        sensitivitySlider.addOnChangeListener { _, value, fromUser ->
            if (fromUser) {
                sensitivityValue.text = getString(R.string.settings_wake_sensitivity) + ": " +
                        value.toInt()
                WakeWordService.setSilenceRms(this, value.toDouble())
            }
        }

        frequencySlider.addOnChangeListener { _, value, fromUser ->
            if (fromUser) {
                val h = UpdateConfig.clampIntervalHours(value.toLong())
                frequencyValue.text = h.toString() + "h"
            }
        }
        frequencySlider.addOnSliderTouchListener(object : Slider.OnSliderTouchListener {
            override fun onStartTrackingTouch(slider: Slider) {}
            override fun onStopTrackingTouch(slider: Slider) {
                val h = UpdateConfig.clampIntervalHours(slider.value.toLong())
                UpdateScheduler.setInterval(this@SettingsActivity, h)
            }
        })
    }

    /** تثبيت قيمة على خطوة المنزلق داخل الحدود — قيم المعايرة الكسرية لا تكسر المنزلق */
    private fun snapToStep(value: Float, from: Float, to: Float, step: Float): Float {
        val clamped = value.coerceIn(from, to)
        val snapped = from + ((clamped - from) / step).roundToInt() * step
        return snapped.coerceIn(from, to)
    }
}
