package com.eiko.app

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.GestureDescription
import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import android.graphics.Color
import android.graphics.Path
import android.graphics.Rect
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.Base64
import android.view.Display
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import org.json.JSONArray
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.ConcurrentHashMap
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * «اليد والعين» في إيكو: خدمة إمكانية الوصول.
 * شجرة العناصر (هذه الخدمة) هي المصدر الأساسي للمعلومات — قاعدة السرعة رقم 1:
 * الصورة (ScreenCaptureService) تُستخدم فقط عند فشل الشجرة أو بطلب المستخدم.
 *
 * تقرأ شجرة الواجهة كـ JSON:
 *   - nodes: القائمة الكاملة (للتوافق مع المهام المحفوظة قديماً)
 *   - ui_tree: نسخة مختصرة (id, text, desc, res, مركز c, خصائص) — للمطابقة السريعة
 *   - active_package + activity: التطبيق والشاشة الحالية
 *   - عناصر حقول كلمات المرور تُعلَّم بـ "password": true — ليُحجب مربعها في أي لقطة
 *
 * وتنفذ الإجراءات (نقر، سحب، كتابة، فتح تطبيقات، لقطة شاشة احتياطية…)
 * عبر خادم HTTP محلي على 127.0.0.1:8080 يستقبل أوامر وكيل بايثون من Termux.
 */
class DeviceControlService : AccessibilityService() {

    companion object {
        const val PORT = 8080

        @Volatile var connected = false
        @Volatile var serverOn = false
        @Volatile var currentPackage = ""
        @Volatile var currentActivity = ""

        private val logs = ArrayDeque<String>(200)

        fun log(line: String) {
            val time = SimpleDateFormat("HH:mm:ss", Locale.US).format(Date())
            synchronized(logs) {
                logs.addLast("[$time] $line")
                while (logs.size > 200) logs.removeFirst()
            }
        }

        fun getLogs(): List<String> = synchronized(logs) { logs.toList() }
    }

    private val mainHandler = Handler(Looper.getMainLooper())
    private var server: ControlServer? = null
    private var lastRoot: AccessibilityNodeInfo? = null
    // ConcurrentHashMap: تُكتب من الخيط الرئيسي عند قراءة الشاشة وتُقرأ من خيط الخادم عند click_node
    private val nodeMap = ConcurrentHashMap<Int, AccessibilityNodeInfo>()
    private var nextNodeId = 1

    // ================= دورة حياة الخدمة =================

    override fun onServiceConnected() {
        super.onServiceConnected()
        connected = true
        log("تم تفعيل خدمة التحكم (إيكو)")
        startServer()
        // M3 — بعد الإقلاع (النظام يعيد ربط خدمة إمكانية الوصول تلقائياً): نبدأ
        // خدمة كلمة التنبيه إن كانت مفعّلة. نوع microphone لا يُسمح ببدئه من
        // BOOT_COMPLETED مباشرة في أندرويد 14 — هذه هي بوابة البدء البديلة،
        // وإن رفض النظام: إشعار بفتح التطبيق (ضغطة واحدة تُفعّل الخدمة).
        // إصلاح انهيار: requestStart يفحص صلاحية الميكروفون أولاً — بدونه
        // كان startForeground بنوع microphone يرمي SecurityException ويطيح بالعملية.
        if (WakeWordService.isEnabled(this)) {
            if (!WakeAudioPermission.granted(this)) {
                log("كلمة التنبيه: صلاحية الميكروفون غير ممنوحة — افتح التطبيق واضغط زر التفعيل")
                WakeNotifier.notifyWakeNeedsStart(this)
            } else try {
                WakeWordService.requestStart(this)
                log("كلمة التنبيه: بدأت تلقائياً مع خدمة التحكم")
            } catch (e: Exception) {
                log("كلمة التنبيه: رفض النظام البدء من الخلفية — افتح التطبيق مرة لتفعيلها يدوياً")
                WakeNotifier.notifyWakeNeedsStart(this)
            }
        }
    }

    override fun onUnbind(intent: Intent?): Boolean {
        connected = false
        stopServer()
        log("تم إيقاف خدمة التحكم")
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        connected = false
        stopServer()
        super.onDestroy()
    }

    override fun onInterrupt() {
        log("تمت مقاطعة الخدمة")
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        when (event?.eventType) {
            AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED -> {
                currentPackage = event.packageName?.toString() ?: currentPackage
                currentActivity = event.className?.toString() ?: currentActivity
            }
        }
        lastRoot = rootInActiveWindow ?: lastRoot
    }

    private fun startServer() {
        if (server != null) return
        try {
            server = ControlServer(this).also { it.start() }
            serverOn = true
            log("الخادم يعمل على 127.0.0.1:$PORT")
        } catch (e: Exception) {
            log("فشل تشغيل الخادم: ${e.message}")
        }
    }

    private fun stopServer() {
        try {
            server?.stop()
        } catch (_: Exception) {
        }
        server = null
        serverOn = false
    }

    // ================= قراءة الشاشة (الشجرة — المصدر الأساسي) =================

    /**
     * قراءة شجرة عناصر الشاشة الحالية كـ JSON.
     * الرد يحتوي: ui_tree (مختصر) + active_package + activity + size + nodes (الكاملة).
     * screenshot_base64 يُضاف فقط من ControlServer إذا طُلب صراحة (?screenshot=1).
     */
    fun buildScreenJson(maxNodes: Int = 300): JSONObject {
        val result = onMain(4000) {
            val root = rootInActiveWindow ?: lastRoot
            if (root == null) {
                JSONObject().put("ok", false).put("error", "لا توجد شاشة نشطة — افتح تطبيقاً أو انتظر ثم أعد المحاولة")
            } else {
                nodeMap.clear()
                nextNodeId = 1
                val nodes = JSONArray()
                val uiTree = JSONArray()
                walkNode(root, 0, 0, nodes, uiTree, maxNodes)
                val m = resources.displayMetrics
                JSONObject()
                    .put("ok", true)
                    .put("app", currentPackage)          // للتوافق مع الإصدار الأول
                    .put("active_package", currentPackage)
                    // الميزة 4 — الاسم الظاهر للتطبيق الحالي (عربي إن وُجد) لأسئلة
                    // «شنو على الشاشة؟» و«وين أنا؟» — بلا أي نموذج
                    .put("app_label", appLabel(currentPackage))
                    .put("activity", currentActivity)
                    .put("size", JSONArray().put(m.widthPixels).put(m.heightPixels))
                    .put("count", nodes.length())
                    .put("ui_tree", uiTree)
                    .put("nodes", nodes)
            }
        }
        return result ?: JSONObject().put("ok", false).put("error", "انتهت مهلة قراءة الشاشة")
    }

    /** الميزة 4 — الاسم الظاهر للتطبيق (ليبل الحزمة) — فارغ عند الفشل الهادئ */
    private fun appLabel(pkg: String): String {
        if (pkg.isEmpty()) return ""
        return try {
            packageManager.getApplicationLabel(
                packageManager.getApplicationInfo(pkg, 0)).toString()
        } catch (_: Exception) {
            ""
        }
    }

    /** المرور على شجرة العناصر وحفظ العناصر المهمة فقط (نص أو قابلة للنقر…)
     *  يبني في نفس المرور: القائمة الكاملة nodes والنسخة المختصرة ui_tree */
    private fun walkNode(
        node: AccessibilityNodeInfo, parentId: Int, depth: Int,
        out: JSONArray, uiTree: JSONArray, maxNodes: Int
    ) {
        if (out.length() >= maxNodes || depth > 40) return
        try {
            val rect = Rect()
            node.getBoundsInScreen(rect)
            val visible = node.isVisibleToUser
            val text = node.text?.toString() ?: ""
            val desc = node.contentDescription?.toString() ?: ""
            val clickable = node.isClickable
            val editable = node.isEditable
            val scrollable = node.isScrollable
            val checkable = node.isCheckable
            val password = node.isPassword
            val resId = node.viewIdResourceName ?: ""

            val interesting = text.isNotEmpty() || desc.isNotEmpty() ||
                    clickable || editable || scrollable || checkable

            if (visible && interesting) {
                val id = nextNodeId++
                nodeMap[id] = node
                val o = JSONObject()
                o.put("id", id)
                o.put("parent", parentId)
                o.put("cls", shortClass(node.className?.toString() ?: ""))
                // الميزة 4 — الشجرة الكاملة: النص، النوع، الحزمة، الإحداثيات،
                // والحالة (مفعّل/معطّل) لكل عنصر — فهم كامل للشاشة بلا صورة
                if (text.isNotEmpty()) o.put("text", truncate(text, 200))
                if (desc.isNotEmpty()) o.put("desc", truncate(desc, 200))
                if (resId.isNotEmpty()) o.put("res", resId.substringAfterLast('/'))
                val nodePkg = node.packageName?.toString() ?: ""
                if (nodePkg.isNotEmpty() && nodePkg != currentPackage) o.put("pkg", nodePkg)
                o.put("b", JSONArray().put(rect.left).put(rect.top).put(rect.right).put(rect.bottom))
                o.put("c", JSONArray().put(rect.centerX()).put(rect.centerY()))
                o.put("enabled", node.isEnabled)
                if (clickable) o.put("clickable", true)
                if (editable) o.put("editable", true)
                if (scrollable) o.put("scrollable", true)
                if (checkable) o.put("checkable", true)
                if (password) o.put("password", true)
                out.put(o)

                // النسخة المختصرة لنفس العنصر — ui_tree
                val u = JSONObject()
                u.put("id", id)
                if (text.isNotEmpty()) u.put("text", truncate(text, 120))
                if (desc.isNotEmpty()) u.put("desc", truncate(desc, 120))
                if (resId.isNotEmpty()) u.put("res", resId.substringAfterLast('/'))
                u.put("c", JSONArray().put(rect.centerX()).put(rect.centerY()))
                if (clickable) u.put("clickable", true)
                if (editable) u.put("editable", true)
                if (scrollable) u.put("scrollable", true)
                if (password) u.put("password", true)
                uiTree.put(u)

                for (i in 0 until node.childCount) {
                    node.getChild(i)?.let { walkNode(it, id, depth + 1, out, uiTree, maxNodes) }
                }
            } else {
                // عنصر حاوية غير مهم: نمر على أبنائه فقط
                for (i in 0 until node.childCount) {
                    node.getChild(i)?.let { walkNode(it, parentId, depth + 1, out, uiTree, maxNodes) }
                }
            }
        } catch (e: Exception) {
            // عنصر انتهت صلاحيته أثناء القراءة — نتجاهله بأمان
        }
    }

    /**
     * مستطيلات حقول كلمات المرور الظاهرة الآن — تُسوَّد في أي لقطة شاشة
     * قبل إرسالها لأي نموذج (قاعدة السرعة رقم 3: حجب الحساس قبل الصورة).
     */
    fun passwordRects(): List<Rect> {
        val rects = onMain(3000) {
            val root = rootInActiveWindow ?: lastRoot ?: return@onMain emptyList<Rect>()
            val found = mutableListOf<Rect>()
            collectPasswordRects(root, found)
            found
        }
        return rects ?: emptyList()
    }

    private fun collectPasswordRects(node: AccessibilityNodeInfo, out: MutableList<Rect>) {
        try {
            if (node.isVisibleToUser && node.isPassword) {
                val r = Rect()
                node.getBoundsInScreen(r)
                out.add(r)
            }
            for (i in 0 until node.childCount) {
                node.getChild(i)?.let { collectPasswordRects(it, out) }
            }
        } catch (_: Exception) {
        }
    }

    // ================= تنفيذ الإجراءات (اليد) =================

    fun doAction(action: String, args: JSONObject): JSONObject {
        log("إجراء: $action")
        return try {
            when (action) {
                "tap" -> actTap(args)
                "long_click" -> actLongClick(args)
                "swipe" -> actSwipe(args)
                "scroll" -> actScroll(args)
                "type" -> actType(args)
                "back" -> global(GLOBAL_ACTION_BACK)
                "home" -> global(GLOBAL_ACTION_HOME)
                "recents" -> global(GLOBAL_ACTION_RECENTS)
                "open_app" -> actOpenApp(args)
                "screenshot" -> actScreenshot(args.optBoolean("mask", true))
                "wait" -> actWait(args)
                "find_and_click" -> actFindAndClick(args)
                "click_node" -> actClickNode(args)
                // الجزء 4 — واتساب: فتح رابط موثوق (wa.me) + زر الإرسال متعدد اللغات + قراءة المحادثة
                "open_url" -> actOpenUrl(args)
                "wa_press_send" -> actWaPressSend(args)
                "read_chat" -> actReadChat(args)
                // الميزة 2 — الروابط العميقة: مكالمة مباشرة، رسالة مُعبأة، مشاركة نص
                "call" -> actCall(args)
                "sms" -> actSms(args)
                "share_text" -> actShareText(args)
                // v2 القسم 10 — أدوات الجهاز (Termux يستدعيها عبر /action بالرمز)
                "set_alarm" -> ToolActions.setAlarm(this, args)
                "set_timer" -> ToolActions.setTimer(this, args)
                "media_control" -> ToolActions.mediaControl(this, args)
                "play_media" -> ToolActions.playMedia(this, args)
                "open_settings_panel" -> ToolActions.openSettingsPanel(this, args)
                "torch" -> ToolActions.torch(this, args)
                "battery" -> ToolActions.battery(this)
                "clipboard_get" -> ToolActions.clipboardGet(this)
                "clipboard_set" -> ToolActions.clipboardSet(this, args)
                else -> err("إجراء غير معروف: $action")
            }
        } catch (e: Exception) {
            err("خطأ أثناء التنفيذ: ${e.message}")
        }
    }

    /**
     * الجزء 4 — فتح رابط (روابط واتساب wa.me أساساً):
     * أنواع مسموحة فقط — https/http و whatsapp — يمنع أي مخطط آخر
     * (intent:// أو مخططات تطبيقات أخرى) من أن يقفز عبر قناة التحكم.
     */
    private fun actOpenUrl(args: JSONObject): JSONObject {
        val url = args.optString("url", "").trim()
        if (url.isEmpty()) return err("open_url يحتاج url")
        val lower = url.lowercase(Locale.US)
        val allowed = lower.startsWith("https://") || lower.startsWith("http://") ||
                lower.startsWith("whatsapp://")
        if (!allowed) return err("مخطط الرابط غير مسموح — فقط https/http/whatsapp")
        return try {
            val intent = Intent(Intent.ACTION_VIEW, android.net.Uri.parse(url))
            intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(intent)
            Thread.sleep(600)
            okRes("فتح الرابط: $url")
        } catch (e: Exception) {
            err("تعذر فتح الرابط: ${e.message}")
        }
    }

    /**
     * الجزء 4 — الضغط على زر الإرسال في واتساب دون الاعتماد على لغة واحدة
     * أو معرّف هش: المباراة بالترتيب — معرّف المورد (res يحتوي "send") ثم
     * وصف المحتوى ثم النص (من قائمة اللغات التي يرسلها الوكيل: عربي/إنجليزي/إيطالي).
     * بعد الضغط نتحقق أن الشاشة تغيّرت — لو تغيّرت الواجهة في تحديث واتساب القادم
     * يفشل الأمر بأمان برسالة واضحة (ولا يرسل شيئاً بالخطأ).
     */
    private fun actWaPressSend(args: JSONObject): JSONObject {
        val texts = mutableListOf<String>()
        val textsArr = args.optJSONArray("texts")
        if (textsArr != null) {
            for (i in 0 until textsArr.length()) textsArr.optString(i, "")?.let { if (it.isNotEmpty()) texts.add(it) }
        }
        val resHint = args.optString("res", "send")
        val beforePackage = currentPackage

        val rect = onMain(4000) {
            val root = rootInActiveWindow ?: lastRoot ?: return@onMain null
            var hitByRes: Rect? = null
            var hitByDesc: Rect? = null
            var hitByText: Rect? = null
            fun visit(node: AccessibilityNodeInfo) {
                try {
                    val res = node.viewIdResourceName?.substringAfterLast('/') ?: ""
                    val desc = node.contentDescription?.toString() ?: ""
                    val text = node.text?.toString() ?: ""
                    if (res.equals(resHint, ignoreCase = true) ||
                        res.lowercase(Locale.US).contains(resHint.lowercase(Locale.US))) {
                        if (node.isVisibleToUser) {
                            val r = Rect()
                            node.getBoundsInScreen(r)
                            if (hitByRes == null) hitByRes = r
                        }
                    }
                    if (desc.isNotEmpty() && texts.any {
                            normalizeArabic(it).equals(normalizeArabic(desc), ignoreCase = true)
                        }) {
                        val r = Rect()
                        node.getBoundsInScreen(r)
                        if (hitByDesc == null) hitByDesc = r
                    }
                    if (text.isNotEmpty() && text.length <= 20 && texts.any {
                            normalizeArabic(it).equals(normalizeArabic(text), ignoreCase = true)
                        }) {
                        val r = Rect()
                        node.getBoundsInScreen(r)
                        if (hitByText == null) hitByText = r
                    }
                } catch (_: Exception) {}
                for (i in 0 until node.childCount) {
                    node.getChild(i)?.let { visit(it) }
                }
            }
            visit(root)
            hitByRes ?: hitByDesc ?: hitByText
        }

        if (rect == null) {
            return err("لم أجد زر الإرسال — ربما الرسالة لم تُكتب بعد أو تغيّرت واجهة واتساب " +
                    "(قابلة لإعادة التعلم: أعد قراءة الشجرة وابحث عن الزر يدوياً)")
        }
        val ok = gestureSync(clickGesture(rect.centerX().toFloat(), rect.centerY().toFloat(), 60))
        if (!ok) return err("فشل النقر على زر الإرسال")
        // تحقق بعد الإجراء: هل واتساب ما زال في المقدمة؟ (الشاشة نفسها أو شاشة المحادثة)
        val after = onMain(2000) { currentPackage }
        if (after != null && beforePackage.isNotEmpty() &&
            !after.startsWith(beforePackage.substringBefore('.'))) {
            return err("بعد الضغط خرجنا من واتساب — أُلغي الإرسال احتياطاً")
        }
        return okRes("ضغطت زر الإرسال (${rect.centerX()},${rect.centerY()})")
    }

    /**
     * الجزء 4 — قراءة المحادثة المفتوحة من شجرة العناصر:
     * عقد نصية غير قابلة للكتابة (الإدخال مستبعد) مرتبة من الأسفل (الأحدث) للأعلى.
     * limit افتراضي 5 رسائل — يعمل على أي لغة ولا يعتمد على معرّفات واتساب.
     */
    private fun actReadChat(args: JSONObject): JSONObject {
        val limit = args.optInt("limit", 5).coerceIn(1, 20)
        val nodes = onMain(4000) {
            val root = rootInActiveWindow ?: lastRoot ?: return@onMain emptyList<Pair<String, Int>>()
            val found = mutableListOf<Pair<String, Int>>()
            fun visit(node: AccessibilityNodeInfo) {
                try {
                    if (node.isVisibleToUser && !node.isEditable && !node.isPassword) {
                        val text = node.text?.toString() ?: ""
                        val desc = node.contentDescription?.toString() ?: ""
                        // نص الرسائل الفعلي — نستبعد الأوصاف القصيرة لأزرار (أيقونات)
                        if (text.length >= 2) {
                            val r = Rect()
                            node.getBoundsInScreen(r)
                            found.add(text.take(200) to r.centerY())
                        } else if (desc.length >= 8) {
                            // وصف طويل قد يكون رسالة صوتية/وسائط — نحتفظ به بترتيبه
                            val r = Rect()
                            node.getBoundsInScreen(r)
                            found.add("[وسائط] " + desc.take(160) to r.centerY())
                        }
                    }
                } catch (_: Exception) {}
                for (i in 0 until node.childCount) {
                    node.getChild(i)?.let { visit(it) }
                }
            }
            visit(root)
            found
        } ?: emptyList()

        // الترتيب عمودياً — الأحدث أسفل الشاشة (نفس نص أطول سطر لا نكرره)
        val sorted = nodes.sortedByDescending { it.second }
        val messages = mutableListOf<String>()
        for ((text, _) in sorted) {
            if (messages.none { normalizeArabic(it) == normalizeArabic(text) }) {
                messages.add(text)
                if (messages.size >= limit) break
            }
        }
        val arr = JSONArray()
        for (m in messages) arr.put(m)
        return JSONObject()
            .put("ok", true)
            .put("package", currentPackage)
            .put("messages", arr)
            .put("count", arr.length())
    }

    /**
     * الميزة 2 — مكالمة مباشرة: ACTION_CALL بـ tel: (تتطلب صلاحية CALL_PHONE
     * المطلوبة من شاشة الأذونات). عند غياب الصلاحية أو رفض النظام: احتياط
     * ACTION_DIAL — تفتح شاشة الاتصال والرقم مُعبأً والمستخدم يضغط الاتصال.
     * في كلا الحالتين يرجع تفصيلاً واضحاً لا خطأ صامتاً (قيد أندرويد 14).
     */
    private fun actCall(args: JSONObject): JSONObject {
        val number = args.optString("number", "").trim()
        if (number.isEmpty()) return err("call يحتاج number")
        val tel = "tel:" + Uri.encode(number)
        return try {
            val intent = Intent(Intent.ACTION_CALL, Uri.parse(tel))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(intent)
            Thread.sleep(400)
            okRes("بدأت مكالمة إلى $number")
        } catch (e: SecurityException) {
            dialFallback(number, "صلاحية الاتصال (CALL_PHONE) غير ممنوحة")
        } catch (e: Exception) {
            dialFallback(number, "تعذر الاتصال المباشر (${e.message})")
        }
    }

    /** احتياط ACTION_DIAL: الرقم مُعبأ بلا صلاحية — المستخدم يضغط زر الاتصال */
    private fun dialFallback(number: String, reason: String): JSONObject {
        return try {
            val intent = Intent(Intent.ACTION_DIAL, Uri.parse("tel:" + Uri.encode(number)))
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(intent)
            Thread.sleep(400)
            okRes("$reason — فتحت شاشة الاتصال والرقم جاهز، اضغط زر الاتصال")
        } catch (e: Exception) {
            err("تعذر فتح شاشة الاتصال: ${e.message}")
        }
    }

    /**
     * الميزة 2 — رسالة SMS مُعبأة: ACTION_SENDTO بـ smsto: — لا تحتاج صلاحية
     * إرسال أصلاً: تطبيق الرسائل يفتح والرقم والنص جاهزان والمستخدم يضغط إرسال.
     */
    private fun actSms(args: JSONObject): JSONObject {
        val number = args.optString("number", "").trim()
        val message = args.optString("message", "")
        if (number.isEmpty()) return err("sms يحتاج number")
        return try {
            val intent = Intent(Intent.ACTION_SENDTO, Uri.parse("smsto:" + Uri.encode(number))).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                if (message.isNotEmpty()) putExtra("sms_body", message)
            }
            startActivity(intent)
            Thread.sleep(400)
            okRes("فتحت الرسائل إلى $number" +
                    (if (message.isNotEmpty()) " والنص مُعبأ — اضغط إرسال" else ""))
        } catch (e: Exception) {
            err("تعذر فتح الرسائل: ${e.message}")
        }
    }

    /** الميزة 2 — مشاركة نص عبر قائمة المشاركة النظامية (ACTION_SEND) */
    private fun actShareText(args: JSONObject): JSONObject {
        val text = args.optString("text", "").trim()
        if (text.isEmpty()) return err("share_text يحتاج text")
        return try {
            val send = Intent(Intent.ACTION_SEND).apply {
                type = "text/plain"
                putExtra(Intent.EXTRA_TEXT, text)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(Intent.createChooser(send, "مشاركة عبر")
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            Thread.sleep(400)
            okRes("فتحت قائمة المشاركة بالنص")
        } catch (e: Exception) {
            err("تعذر فتح المشاركة: ${e.message}")
        }
    }

    private fun actTap(args: JSONObject): JSONObject {
        if (!args.has("x") || !args.has("y")) return err("tap يحتاج x و y")
        val x = args.optDouble("x").toFloat()
        val y = args.optDouble("y").toFloat()
        val ok = gestureSync(clickGesture(x, y, 60))
        return if (ok) okRes("تم النقر على ($x, $y)") else err("فشل النقر — قد تكون الإحداثيات خارج الشاشة")
    }

    private fun actLongClick(args: JSONObject): JSONObject {
        if (!args.has("x") || !args.has("y")) return err("long_click يحتاج x و y")
        val x = args.optDouble("x").toFloat()
        val y = args.optDouble("y").toFloat()
        val ok = gestureSync(clickGesture(x, y, 700))
        return if (ok) okRes("تم الضغط المطوّل على ($x, $y)") else err("فشل الضغط المطوّل")
    }

    private fun actSwipe(args: JSONObject): JSONObject {
        if (!args.has("x1") || !args.has("y1") || !args.has("x2") || !args.has("y2")) {
            return err("swipe يحتاج x1 و y1 و x2 و y2")
        }
        val x1 = args.optDouble("x1").toFloat()
        val y1 = args.optDouble("y1").toFloat()
        val x2 = args.optDouble("x2").toFloat()
        val y2 = args.optDouble("y2").toFloat()
        val duration = args.optLong("duration", 300L).coerceIn(100L, 2000L)
        val ok = gestureSync(swipeGesture(x1, y1, x2, y2, duration))
        return if (ok) okRes("تم السحب من ($x1,$y1) إلى ($x2,$y2)") else err("فشل السحب")
    }

    private fun actScroll(args: JSONObject): JSONObject {
        val direction = args.optString("direction", "down")
        val m = resources.displayMetrics
        val cx = args.optDouble("x", m.widthPixels / 2.0).toFloat()
        val cy = args.optDouble("y", m.heightPixels / 2.0).toFloat()
        val dx = m.widthPixels * 0.35f
        val dy = m.heightPixels * 0.35f
        val coords: List<Float> = when (direction) {
            // "down" = عرض المحتوى الأسفل (الإصبع يصعد)
            "down" -> listOf(cx, cy + dy, cx, cy - dy)
            // "up" = عرض المحتوى الأعلى (الإصبع ينزل)
            "up" -> listOf(cx, cy - dy, cx, cy + dy)
            "left" -> listOf(cx + dx, cy, cx - dx, cy)
            "right" -> listOf(cx - dx, cy, cx + dx, cy)
            else -> return err("direction يجب أن تكون up أو down أو left أو right")
        }
        val ok = gestureSync(swipeGesture(coords[0], coords[1], coords[2], coords[3], 400))
        return if (ok) okRes("تم التمرير ($direction)") else err("فشل التمرير")
    }

    /**
     * كتابة نص — يدعم العربية طبيعياً عبر ACTION_SET_TEXT،
     * مع بديل تلقائي عبر الحافظة (اللصق) إن رفض الحقل الطريقة الأولى.
     */
    private fun actType(args: JSONObject): JSONObject {
        val text = args.optString("text", "")
        if (text.isEmpty()) return err("type يحتاج text")
        val result = onMain(5000) {
            val root = rootInActiveWindow ?: lastRoot
            val focused = root?.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
            if (focused != null && focused.isEditable) {
                val setArgs = Bundle()
                setArgs.putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
                val ok = focused.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, setArgs)
                if (ok) {
                    okRes("تمت كتابة النص: $text")
                } else {
                    clipboardPaste(focused, text)
                }
            } else {
                err("لا يوجد حقل كتابة مفعّل — انقر على حقل الكتابة أولاً ثم أعد type")
            }
        }
        return result ?: err("انتهت مهلة الكتابة")
    }

    /** البديل: وضع النص في الحافظة ثم لصقه في العنصر */
    private fun clipboardPaste(node: AccessibilityNodeInfo, text: String): JSONObject {
        return try {
            val clipboard = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
            clipboard.setPrimaryClip(ClipData.newPlainText("eiko", text))
            val ok = node.performAction(AccessibilityNodeInfo.ACTION_PASTE)
            if (ok) okRes("تم لصق النص عبر الحافظة") else err("رفض الحقل الكتابة واللصق")
        } catch (e: Exception) {
            err("فشل اللصق: ${e.message}")
        }
    }

    private fun global(actionCode: Int): JSONObject {
        val ok = performGlobalAction(actionCode)
        return if (ok) okRes("تم تنفيذ الإجراء العام") else err("فشل الإجراء العام")
    }

    /** فتح تطبيق بالاسم العربي/الإنجليزي أو باسم الحزمة */
    private fun actOpenApp(args: JSONObject): JSONObject {
        val query = args.optString("app", args.optString("package", ""))
        if (query.isEmpty()) return err("open_app يحتاج app (اسم التطبيق أو الحزمة)")
        val pm = packageManager

        // ١) إن كان المدخل اسم حزمة مباشراً مثل com.instagram.android
        val direct = try {
            pm.getLaunchIntentForPackage(query)
        } catch (e: Exception) {
            null
        }
        if (direct != null) {
            direct.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            startActivity(direct)
            Thread.sleep(600)
            return okRes("تم فتح $query")
        }

        // ٢) البحث بالاسم الظاهر (الليبل)
        val main = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val activities = pm.queryIntentActivities(main, 0)
        val nq = normalizeArabic(query)
        for (info in activities) {
            val label = info.loadLabel(pm).toString()
            if (normalizeArabic(label).contains(nq)) {
                val intent = pm.getLaunchIntentForPackage(info.activityInfo.packageName)
                if (intent != null) {
                    intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                    startActivity(intent)
                    Thread.sleep(600)
                    return okRes("تم فتح $label (${info.activityInfo.packageName})")
                }
            }
        }
        return err("لم أجد تطبيقاً باسم: $query — انظر قائمة التطبيقات من /apps")
    }

    /**
     * لقطة الشاشة الاحتياطية عبر إمكانية الوصول (الأصل: MediaProjection في
     * ScreenCaptureService). تُرجع JPEG مرمّزة base64، مع حجب حقول كلمات المرور.
     */
    private fun actScreenshot(mask: Boolean): JSONObject {
        val latch = CountDownLatch(1)
        var resultJson: JSONObject? = null
        takeScreenshot(Display.DEFAULT_DISPLAY, mainExecutor, object : AccessibilityService.TakeScreenshotCallback {
            override fun onSuccess(snapshot: AccessibilityService.ScreenshotResult) {
                // إصلاح تسريب: HardwareBuffer كان يُغلق في مسار النجاح فقط —
                // أي فشل في التحويل أو الضغط كان يتركه مفتوحاً (ذاكرة رسومية).
                var hardware: android.hardware.HardwareBuffer? = null
                try {
                    hardware = snapshot.hardwareBuffer
                        ?: throw IllegalStateException("لا يوجد مخزن للصورة")
                    val hwBitmap = Bitmap.wrapHardwareBuffer(hardware, null)
                        ?: throw IllegalStateException("تعذر تحويل اللقطة إلى صورة")
                    val software = hwBitmap.copy(Bitmap.Config.ARGB_8888, false)
                    // حجب الحقول الحساسة قبل الخروج بالصورة (إن طُلب الحجب)
                    if (mask) maskPasswordRects(software)
                    val bos = ByteArrayOutputStream()
                    software.compress(Bitmap.CompressFormat.JPEG, 60, bos)
                    val b64 = Base64.encodeToString(bos.toByteArray(), Base64.NO_WRAP)
                    resultJson = JSONObject()
                        .put("ok", true)
                        .put("width", software.width)
                        .put("height", software.height)
                        .put("masked", mask)
                        .put("image_base64_jpeg", b64)
                    software.recycle()
                } catch (e: Exception) {
                    resultJson = err("فشل معالجة اللقطة: ${e.message}")
                } finally {
                    try { hardware?.close() } catch (_: Exception) {}
                    latch.countDown()
                }
            }

            override fun onFailure(errorCode: Int) {
                resultJson = err("فشل التقاط الشاشة (رمز الخطأ $errorCode)")
                latch.countDown()
            }
        })
        latch.await(5000, TimeUnit.MILLISECONDS)
        return resultJson ?: err("انتهت مهلة التقاط الشاشة")
    }

    /** تسويد مستطيلات حقول كلمات المرور فوق الصورة */
    private fun maskPasswordRects(bmp: Bitmap) {
        try {
            val rects = passwordRects()
            if (rects.isEmpty()) return
            val canvas = Canvas(bmp)
            val paint = Paint().apply { color = Color.BLACK }
            for (r in rects) canvas.drawRect(r, paint)
        } catch (_: Exception) {
        }
    }

    private fun actWait(args: JSONObject): JSONObject {
        val ms = args.optLong("ms", 1000L).coerceIn(100L, 5000L)
        Thread.sleep(ms)
        return okRes("انتظرنا $ms ميلي ثانية")
    }

    /**
     * البحث عن عنصر بنصه ثم النقر عليه.
     * ملاحظة مهمة: البحث يحدث على الخيط الرئيسي، أما الإيماءة فتُرسل من خيط الخادم —
     * لأن نتيجة الإيماءة تُسلَّم على الخيط الرئيسي نفسه، وإرسالها منه يسبب جموداً حتى المهلة.
     */
    private fun actFindAndClick(args: JSONObject): JSONObject {
        val query = args.optString("text",
            args.optString("desc", args.optString("q", "")))
        if (query.isEmpty()) return err("find_and_click يحتاج text (نص العنصر الظاهر)")
        val rect = onMain(4000) {
            val root = rootInActiveWindow ?: lastRoot ?: return@onMain null
            val target = findNode(root, query) ?: return@onMain null
            val r = Rect()
            try {
                target.getBoundsInScreen(r)
                r
            } catch (e: Exception) {
                null
            }
        }
        if (rect == null) {
            return err("لم أجد عنصراً يحتوي: $query — جرّب scroll ثم أعد المحاولة")
        }
        val x = rect.centerX().toFloat()
        val y = rect.centerY().toFloat()
        val ok = gestureSync(clickGesture(x, y, 60))
        return if (ok) okRes("تم النقر على '$query' في ($x,$y)") else err("فشل النقر على '$query'")
    }

    /** النقر على عنصر برقمه id من آخر قراءة شاشة (قراءة العنصر على الخيط الرئيسي ثم الإيماءة من خيط الخادم) */
    private fun actClickNode(args: JSONObject): JSONObject {
        val id = args.optInt("id", -1)
        if (id == -1) return err("click_node يحتاج id من شجرة الشاشة")
        val rect = onMain(3000) {
            val node = nodeMap[id] ?: return@onMain null
            val r = Rect()
            try {
                node.getBoundsInScreen(r)
                r
            } catch (e: Exception) {
                null
            }
        }
        if (rect == null) {
            return err("لا يوجد عنصر بهذا الرقم أو انتهت صلاحيته — أعد قراءة الشاشة بـ /screen")
        }
        val ok = gestureSync(clickGesture(rect.centerX().toFloat(), rect.centerY().toFloat(), 60))
        return if (ok) okRes("تم النقر على العنصر رقم $id") else err("فشل النقر على العنصر $id")
    }

    // ================= أدوات مساعدة =================

    /** قائمة التطبيقات القابلة للفتح (اسم + حزمة + رقم الإصدار M4) */
    fun appsJson(): JSONObject {
        val pm = packageManager
        val main = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val activities = pm.queryIntentActivities(main, 0)
        val arr = JSONArray()
        for (info in activities) {
            try {
                val o = JSONObject()
                o.put("app", info.loadLabel(pm).toString())
                o.put("package", info.activityInfo.packageName)
                // M4 — رقم إصدار التطبيق: يكشف سجل الوكيل تحديثه فيعلّم مساراته
                // «تحتاج مراجعة» (يحتاج QUERY_ALL_PACKAGES — موجودة)
                o.put("vc", try {
                    @Suppress("DEPRECATION")
                    pm.getPackageInfo(info.activityInfo.packageName, 0).versionCode
                } catch (_: Exception) { 0 })
                arr.put(o)
            } catch (_: Exception) {
            }
        }
        return JSONObject().put("ok", true).put("apps", arr)
    }

    /** البحث في الشجرة عن عنصر بنص أو وصف أو معرف قريب من الاستعلام */
    private fun findNode(root: AccessibilityNodeInfo, query: String): AccessibilityNodeInfo? {
        val nq = normalizeArabic(query)
        var best: AccessibilityNodeInfo? = null
        var bestScore = 0

        fun visit(node: AccessibilityNodeInfo) {
            if (bestScore == 100) return
            val text = node.text?.toString() ?: ""
            val desc = node.contentDescription?.toString() ?: ""
            val res = node.viewIdResourceName?.substringAfterLast('/') ?: ""
            for (s in listOf(text, desc, res)) {
                if (s.isEmpty()) continue
                val ns = normalizeArabic(s)
                if (ns == nq) {
                    best = node
                    bestScore = 100
                    return
                }
                if (ns.contains(nq)) {
                    val score = nq.length * 100 / ns.length
                    if (score > bestScore) {
                        bestScore = score
                        best = node
                    }
                }
            }
            for (i in 0 until node.childCount) {
                node.getChild(i)?.let { visit(it) }
            }
        }
        visit(root)
        return if (bestScore >= 40) best else null
    }

    /** تشغيل كتلة على الخيط الرئيسي وانتظار نتيجتها (قراءة العقد يجب أن تحدث فيه) */
    private fun <T> onMain(timeoutMs: Long, block: () -> T): T? {
        var result: T? = null
        val latch = CountDownLatch(1)
        mainHandler.post {
            result = block()
            latch.countDown()
        }
        latch.await(timeoutMs, TimeUnit.MILLISECONDS)
        return result
    }

    /** تنفيذ إيماءة وانتظار اكتمالها فعلياً قبل الرد على الوكيل */
    private fun gestureSync(gesture: GestureDescription, timeoutMs: Long = 3000): Boolean {
        val latch = CountDownLatch(1)
        var completed = false
        dispatchGesture(gesture, object : AccessibilityService.GestureResultCallback() {
            override fun onCompleted(gestureDescription: GestureDescription?) {
                completed = true
                latch.countDown()
            }

            override fun onCancelled(gestureDescription: GestureDescription?) {
                latch.countDown()
            }
        }, null)
        latch.await(timeoutMs, TimeUnit.MILLISECONDS)
        return completed
    }

    private fun clickGesture(x: Float, y: Float, duration: Long): GestureDescription {
        val path = Path()
        path.moveTo(x, y)
        val stroke = GestureDescription.StrokeDescription(path, 0, duration)
        return GestureDescription.Builder().addStroke(stroke).build()
    }

    private fun swipeGesture(x1: Float, y1: Float, x2: Float, y2: Float, duration: Long): GestureDescription {
        val path = Path()
        path.moveTo(x1, y1)
        path.lineTo(x2, y2)
        val stroke = GestureDescription.StrokeDescription(path, 0, duration)
        return GestureDescription.Builder().addStroke(stroke).build()
    }

    private fun shortClass(full: String): String {
        return if (full.contains('.')) full.substringAfterLast('.') else full
    }

    private fun truncate(s: String, max: Int): String {
        return if (s.length <= max) s else s.substring(0, max) + "…"
    }

    /** توحيد النص العربي للمقارنة (إزالة التشكيل وتوحيد الهمزات) */
    private fun normalizeArabic(s: String): String {
        var t = s.lowercase(Locale.getDefault())
        t = t.replace(Regex("[\\u064B-\\u0652]"), "")
        t = t.replace("ـ", "") // إزالة حرف التطويل (U+0640)
        t = t.replace("أ", "ا").replace("إ", "ا").replace("آ", "ا")
        t = t.replace("ة", "ه").replace("ى", "ي")
        return t.trim()
    }

    private fun okRes(detail: String): JSONObject = JSONObject().put("ok", true).put("detail", detail)

    private fun err(msg: String): JSONObject = JSONObject().put("ok", false).put("error", msg)
}