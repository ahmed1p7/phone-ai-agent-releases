package com.eiko.app

import android.content.Context
import android.database.Cursor
import android.net.Uri
import android.provider.ContactsContract
import org.json.JSONArray
import org.json.JSONObject

/**
 * الجزء 4 — قراءة جهات الاتصال من مزوّد الاتصالات في أندرويد:
 * - الإذن READ_CONTACTS يُطلب من المستخدم صراحة في الواجهة (زر في دليل الإعداد
 *   أو عند أول استخدام) — لا صلاحية صامتة ولا خروج أي اسم من الهاتف:
 *   الإجابة تمر عبر الخادم المحلي 127.0.0.1 فقط لوكيل Termux المقترن برمز الإقران.
 * - بديل بلا إذن: termux-contact-list في Termux (يطلب إذن Termux:API نفسه) —
 *   الوكيل يجرب نقطة النهاية هنا أولاً ثم البديل (انظر phone.contacts في بايثون).
 */
object ContactsProvider {

    private const val MAX_RESULTS = 30

    /**
     * البحث في جهات الاتصال بالاسم (تحتاج READ_CONTACTS ممنوحة).
     * query فارغ = أول N جهة. النتيجة: [{name, number}] مرتبة بالاسم.
     */
    fun search(context: Context, query: String, limit: Int = MAX_RESULTS): JSONObject {
        val arr = JSONArray()
        if (!hasPermission(context)) {
            return JSONObject()
                .put("ok", false)
                .put("permission", true)
                .put("error", "صلاحية جهات الاتصال غير ممنوحة — امنحها من شاشة إيكو (زر طلب الإذن)")
        }
        val capped = limit.coerceIn(1, 100)
        val selection = if (query.isBlank()) null else
            ContactsContract.Contacts.DISPLAY_NAME + " LIKE ?"
        val args = if (query.isBlank()) null else arrayOf("%$query%")
        var cursor: Cursor? = null
        try {
            cursor = context.contentResolver.query(
                ContactsContract.Contacts.CONTENT_URI,
                arrayOf(
                    ContactsContract.Contacts._ID,
                    ContactsContract.Contacts.DISPLAY_NAME,
                    ContactsContract.Contacts.HAS_PHONE_NUMBER
                ),
                selection, args,
                ContactsContract.Contacts.DISPLAY_NAME + " ASC"
            )
            var count = 0
            while (cursor != null && cursor.moveToNext() && count < capped) {
                val id = cursor.getLong(0)
                val name = cursor.getString(1) ?: continue
                val hasPhone = cursor.getInt(2) != 0
                if (!hasPhone) continue
                val number = firstNumber(context, id) ?: continue
                val o = JSONObject()
                    .put("name", name.take(60))
                    .put("number", number.take(20))
                arr.put(o)
                count++
            }
        } catch (e: Exception) {
            return JSONObject().put("ok", false)
                .put("error", "تعذر قراءة جهات الاتصال: ${e.message}")
        } finally {
            try { cursor?.close() } catch (_: Exception) {}
        }
        return JSONObject()
            .put("ok", true)
            .put("contacts", arr)
            .put("count", arr.length())
    }

    /** أول رقم هاتف لجهة الاتصال (موبايل مفضلاً — نأخذ الأول المتاح) */
    private fun firstNumber(context: Context, contactId: Long): String? {
        var c: Cursor? = null
        return try {
            c = context.contentResolver.query(
                ContactsContract.CommonDataKinds.Phone.CONTENT_URI,
                arrayOf(ContactsContract.CommonDataKinds.Phone.NUMBER),
                ContactsContract.CommonDataKinds.Phone.CONTACT_ID + " = ?",
                arrayOf(contactId.toString()),
                null
            )
            if (c != null && c.moveToFirst()) c.getString(0) else null
        } catch (_: Exception) {
            null
        } finally {
            try { c?.close() } catch (_: Exception) {}
        }
    }

    fun hasPermission(context: Context): Boolean =
        context.checkSelfPermission(android.Manifest.permission.READ_CONTACTS) ==
                android.content.pm.PackageManager.PERMISSION_GRANTED

    /** شكل الاستجابة المتوافق مع نقطة النهاية (يستخدمه ControlServer) */
    fun endpointJson(context: Context, query: String, limit: Int): JSONObject {
        val res = search(context, query, limit)
        res.put("source", "contacts_provider")
        return res
    }
}
