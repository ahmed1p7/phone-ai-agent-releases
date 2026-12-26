package com.eiko.app

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.Rect
import android.hardware.display.VirtualDisplay
import android.media.Image
import android.media.ImageReader
import android.media.projection.MediaProjection
import android.media.projection.MediaProjectionManager
import android.os.Build
import android.os.Handler
import android.os.HandlerThread
import android.os.IBinder
import android.os.SystemClock
import android.util.Base64
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import java.util.concurrent.atomic.AtomicReference

/**
 * «العين» الثانية لإيكو — خدمة التقاط الشاشة عبر MediaProjection (الخطوة 2).
 *
 * تعمل بالتوازي مع DeviceControlService (خدمة إمكانية الوصول):
 *  - شجرة العناصر هي المصدر الأساسي للمعلومات (قاعدة السرعة رقم 1).
 *  - لقطة الشاشة تُطلب فقط إذا: فشلت شجرة العناصر في تحديد الهدف،
 *    أو طلب المستخدم ذلك صراحة.
 *
 * عند كل لقطة تُحجب (تسوَّد) مستطيلات حقول كلمات المرور قبل ترميز الصورة —
 * إذ لا تُرسل أي صورة لأي نموذج إلا بعد حجب الحساس (قاعدة السرعة رقم 3).
 *
 * التشغيل: يطلب المستخدم الإذن مرة واحدة من MainActivity (زر «تفعيل التقاط
 * الشاشة»)، فتبدأ هذه الخدمة الأمامية وتبقى جاهزة. الوكيل في Termux يطلب
 * اللقطة عبر GET /screenshot على الخادم المحلي 127.0.0.1:8080.
 */
class ScreenCaptureService : Service() {

    companion object {
        const val CHANNEL_ID = "eiko_capture"
        const val NOTIFICATION_ID = 2

        /** مثبت الخدمة الحالي — يقرؤه ControlServer لطلب اللقطات */
        @Volatile var current: ScreenCaptureService? = null

        /**
         * بدء الخدمة بعد موافقة المستخدم على إذن MediaProjection.
         * تُستدعى من MainActivity بعد نتيجة نافذة إذن النظام.
         */
        fun requestStart(context: Context, resultCode: Int, data: Intent) {
            val intent = Intent(context, ScreenCaptureService::class.java)
            intent.putExtra("result_code", resultCode)
            intent.putExtra("result_data", data)
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(intent)
            } else {
                context.startService(intent)
            }
        }

        /** هل الخدمة جاهزة لالتقاط الشاشة؟ */
        val active: Boolean get() = current != null && current!!.isReady
    }

    // حالة الخدمة
    private var projection: MediaProjection? = null
    private var virtualDisplay: VirtualDisplay? = null
    private var imageReader: ImageReader? = null
    private var captureThread: HandlerThread? = null
    private var captureHandler: Handler? = null
    private var width = 0
    private var height = 0

    /** هل اكتمل الإعداد (إسقاط الشاشة الافتراضي يعمل)؟ */
    var isReady = false
        private set

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        current = this
        // إصلاح تسريب: إعادة منح الإذن أثناء تشغيل خدمة قائمة كانت تتراكم موارد
        // (إسقاط/شاشة افتراضية/قارئ صور/خيط) — نحرر القديم قبل إنشاء الجديد.
        releaseCaptureResources()
        startForegroundWithNotification()

        val code = intent?.getIntExtra("result_code", 0) ?: 0
        @Suppress("DEPRECATION")
        val data: Intent? = if (Build.VERSION.SDK_INT >= 33) {
            intent?.getParcelableExtra("result_data", Intent::class.java)
        } else {
            intent?.getParcelableExtra("result_data")
        }
        if (code == 0 || data == null) {
            DeviceControlService.log("التقاط الشاشة: لا توجد نتيجة إذن — اضغط «تفعيل التقاط الشاشة» في التطبيق")
            stopSelf()
            return START_NOT_STICKY
        }

        try {
            val mpm = getSystemService(Context.MEDIA_PROJECTION_SERVICE) as MediaProjectionManager
            // على أندرويد 14+ يجب بدء الخدمة الأمامية (أعلاه) قبل إنشاء الإسقاط
            val proj = mpm.getMediaProjection(code, data)
                ?: throw IllegalStateException("رفض النظام منح إسقاط الشاشة")
            projection = proj

            // على أندرويد 14+ يجب تسجيل callback قبل createVirtualDisplay
            proj.registerCallback(object : MediaProjection.Callback() {
                override fun onStop() {
                    DeviceControlService.log("أوقف النظام إسقاط الشاشة")
                    stopSelf()
                }
            }, captureHandler ?: Handler(mainLooper))

            val metrics = resources.displayMetrics
            width = metrics.widthPixels
            height = metrics.heightPixels

            captureThread = HandlerThread("eiko-capture").also { it.start() }
            captureHandler = Handler(captureThread!!.looper)

            imageReader = ImageReader.newInstance(width, height, PixelFormat.RGBA_8888, 2)
            virtualDisplay = proj.createVirtualDisplay(
                "eiko-screen", width, height, metrics.densityDpi,
                0 /* flags */, imageReader!!.surface, null, captureHandler
            )
            isReady = true
            DeviceControlService.log("الرؤية (التقاط الشاشة) جاهزة — ${width}x${height}")
        } catch (e: Exception) {
            DeviceControlService.log("فشل بدء التقاط الشاشة: ${e.message}")
            stopSelf()
        }
        return START_NOT_STICKY
    }

    /** تحرير كل موارد الالتقاط — يُستدعى عند إعادة البدء وعند الإيقاف (إصلاح تسريب MediaProjection) */
    private fun releaseCaptureResources() {
        try { virtualDisplay?.release() } catch (_: Exception) {}
        try { projection?.stop() } catch (_: Exception) {}
        try { imageReader?.close() } catch (_: Exception) {}
        try { captureThread?.quitSafely() } catch (_: Exception) {}
        virtualDisplay = null
        projection = null
        imageReader = null
        captureThread = null
        captureHandler = null
        isReady = false
    }

    override fun onDestroy() {
        releaseCaptureResources()
        current = null
        DeviceControlService.log("أُوقفت خدمة التقاط الشاشة")
        super.onDestroy()
    }

    /**
     * التقاط لقطة الآن وحجب المستطيلات الحساسة (كلمات المرور) — JPEG مرمّز base64.
     * تُستدعى من ControlServer عند GET /screenshot.
     * maskRects: مستطيلات الحقول الحساسة من شجرة العناصر الحالية.
     */
    fun captureBlocking(maskRects: List<Rect>, waitFirstMs: Long = 1200): JSONObject {
        if (!isReady) {
            return errJson("خدمة التقاط الشاشة غير جاهزة")
        }
        val resultRef = AtomicReference<JSONObject?>(null)
        val latch = CountDownLatch(1)
        captureHandler?.post {
            var image: Image? = null
            try {
                // أول لقطة بعد الإقلاع تحتاج لحظة حتى تتوفر — ننتظرها قليلاً
                val startWait = SystemClock.elapsedRealtime()
                while (image == null && SystemClock.elapsedRealtime() - startWait < waitFirstMs) {
                    SystemClock.sleep(40)
                    image = imageReader?.acquireLatestImage()
                }
                if (image == null) throw IllegalStateException("لم تتوفر صورة من الشاشة")
                val plane = image!!.planes[0]
                val buffer = plane.buffer
                val pixelStride = plane.pixelStride
                val rowStride = plane.rowStride
                val rowPadding = rowStride - pixelStride * width
                var bmp = Bitmap.createBitmap(
                    width + rowPadding / pixelStride, height, Bitmap.Config.ARGB_8888
                )
                bmp.copyPixelsFromBuffer(buffer)
                image!!.close()   // أغلقنا الصورة هنا — أخيراً يغلق ما تبقى عند أي استثناء (إصلاح تسريب)
                image = null
                if (rowPadding > 0) {
                    val cropped = Bitmap.createBitmap(bmp, 0, 0, width, height)
                    bmp.recycle()
                    bmp = cropped
                }
                // حجب الحقول الحساسة قبل أي استخدام للصورة
                if (maskRects.isNotEmpty()) {
                    val canvas = Canvas(bmp)
                    val paint = Paint().apply { color = Color.BLACK }
                    for (r in maskRects) canvas.drawRect(r, paint)
                }
                val bos = ByteArrayOutputStream()
                bmp.compress(Bitmap.CompressFormat.JPEG, 60, bos)
                bmp.recycle()
                resultRef.set(
                    JSONObject()
                        .put("ok", true)
                        .put("width", width)
                        .put("height", height)
                        .put("masked", maskRects.isNotEmpty())
                        .put("image_base64_jpeg", Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP))
                )
            } catch (e: Exception) {
                resultRef.set(errJson("فشل الالتقاط: ${e.message}"))
            } finally {
                // إصلاح تسريب: فشل بعد أخذ الصورة (مثل فشل createBitmap)
                // كان يترك Image مفتوحة فيقفل قارئ الصور — الإغلاق دائماً هنا
                try { image?.close() } catch (_: Exception) {}
                latch.countDown()
            }
        }
        latch.await(waitFirstMs + 4000, TimeUnit.MILLISECONDS)
        return resultRef.get() ?: errJson("انتهت مهلة التقاط الشاشة")
    }

    // ================= الخدمة الأمامية والإشعار =================

    private fun startForegroundWithNotification() {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= 26) {
            val channel = NotificationChannel(
                CHANNEL_ID, "التقاط الشاشة", NotificationManager.IMPORTANCE_LOW
            )
            nm.createNotificationChannel(channel)
        }
        val pi = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java),
            if (Build.VERSION.SDK_INT >= 23) PendingIntent.FLAG_IMMUTABLE else 0
        )
        @Suppress("DEPRECATION")
        val notification: Notification = if (Build.VERSION.SDK_INT >= 26) {
            Notification.Builder(this, CHANNEL_ID)
                .setContentTitle("إيكو")
                .setContentText("خدمة التقاط الشاشة تعمل — تُستخدم فقط عند فشل شجرة العناصر")
                .setSmallIcon(android.R.drawable.ic_menu_camera)
                .setContentIntent(pi)
                .build()
        } else {
            @Suppress("DEPRECATION")
            Notification.Builder(this)
                .setContentTitle("إيكو")
                .setContentText("خدمة التقاط الشاشة تعمل")
                .setSmallIcon(android.R.drawable.ic_menu_camera)
                .setContentIntent(pi)
                .build()
        }
        if (Build.VERSION.SDK_INT >= 29) {
            startForeground(NOTIFICATION_ID, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_MEDIA_PROJECTION)
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun errJson(msg: String): JSONObject =
        JSONObject().put("ok", false).put("error", msg)
}
