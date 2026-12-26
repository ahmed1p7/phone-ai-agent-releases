package com.eiko.app

/**
 * تفاصيل التحديث الجديد الموجود على القناة.
 * sha256: بصمة ملف الـ APK (الوحدة 0) — تُقارن قبل التثبيت؛ غيابها = رفض التثبيت.
 */
data class UpdateInfo(
    val versionName: String,
    val versionCode: Int,
    val notes: String,
    val apkUrl: String,
    val apkSize: Long,
    val releaseUrl: String,
    val sha256: String = ""
)
