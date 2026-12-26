#!/data/data/com.termux/files/usr/bin/bash
# سكربت تجهيز Termux لإيكو — شغّله مرة واحدة هكذا:
#   bash setup.sh

set -e

echo "== [1/8] تحديث الحزم =="
pkg update -y

echo "== [2/8] تثبيت بايثون و termux-api و curl =="
pkg install -y python termux-api curl

echo "== [3/8] السماح بالوصول للتخزين (مجلد /sdcard/Eiko) =="
echo "ستُفتح نافذة إذن التخزين — وافق عليها (تحتاجها مرة واحدة فقط)."
termux-setup-storage || true

echo "== [4/8] تجهيز مجلدات بيانات إيكو في /sdcard/Eiko =="
mkdir -p /sdcard/Eiko/logs /sdcard/Eiko/screens /sdcard/Eiko/models 2>/dev/null || {
  echo "(تعذر الآن — سيجرب إيكو إنشاءها عند أول تشغيل بعد منح الإذن)"
}

echo "== [5/8] ملف الأسرار ~/eiko/secrets.json (خارج git) =="
# ملف الأسرار يُنشأ فارغاً إن لم يكن موجوداً — رمز الإقران يُخزن فيه لاحقاً
# بأمر: python eiko.py --pair-token <الرمز المنسوخ من شاشة تطبيق إيكو>
SECRETS="$(cd "$(dirname "$0")/.." && pwd)/secrets.json"
if [ ! -f "$SECRETS" ]; then
  printf '{}' > "$SECRETS"
  chmod 600 "$SECRETS" 2>/dev/null || true
  echo "أُنشئ: $SECRETS (فارغ — سيُملأ بالرمز عند الإقران)"
else
  echo "موجود: $SECRETS"
fi

echo "== [7/8] الإقلاع التلقائي للوكيل الدائم (M2 — Termux:Boot) =="
BOOT_DIR="$HOME/.termux/boot"
mkdir -p "$BOOT_DIR"
TERMUX_DIR="$(cd "$(dirname "$0")" && pwd)"
cat > "$BOOT_DIR/eiko-boot.sh" <<EOF
#!/data/data/com.termux/files/usr/bin/sh
# M2 — بدء وكيل إيكو الدائم بعد إقلاع الهاتف (ركّبه setup.sh)
export PATH="/data/data/com.termux/files/usr/bin:\$PATH"
sleep 15   # انتظار استقرار النظام بعد الإقلاع
bash "$TERMUX_DIR/eiko-daemon.sh" >/dev/null 2>&1 &
EOF
chmod +x "$BOOT_DIR/eiko-boot.sh"
echo "رُكّب سكربت البدء: $BOOT_DIR/eiko-boot.sh"
echo "مطلوب منك مرة واحدة: ثبّت تطبيق Termux:Boot من F-Droid وافتحه مرة"
echo "ليمنح نفسه الإذن — بعدها يبدأ إيكو تلقائياً مع كل إقلاع للهاتف."

echo "== [8/8] تحقق سريع + خطوات سامسونج المطلوبة =="
python --version

echo ""
echo "=========================================="
echo " تم التجهيز. إيكو جاهز:"
echo " للتشغيل:      python eiko.py \"افتح إنستغرام\""
echo " للصوت:        python eiko.py --listen  (اناديه: يا إيكو + الأمر)"
echo " للوكيل الدائم (M2):"
echo "   python eiko.py --daemon-start"
echo "   python eiko.py --daemon-status"
echo "   python eiko.py --daemon-stop"
echo " لتعليم مهمة:  python train.py demo \"اسم المهمة\""
echo ""
echo " مهم بعد تثبيت تطبيق إيكو (مرة واحدة فقط):"
echo "   افتح تطبيق إيكو ← انسخ «رمز الإقران» من الشاشة ← ثم هنا:"
echo "   python eiko.py --pair-token <الرمز>"
echo " بدون الإقران يرفض التطبيق طلبات الوكيل (401)."
echo ""
echo " مهم للوكيل الدائم على سامسونج (A54/أندرويد 14):"
echo "   الإعدادات ← التطبيقات ← لكل من: Termux و Termux:API و Termux:Boot"
echo "   ← البطارية ← «غير مقيد» (Unrestricted) — وإلا سيقتل النظام الوكيل."
echo "   ولا تحذف إشعار «إيكو يعمل في الخلفية» (فيه زر الإيقاف)."
echo ""
echo " لا يحتاج إيكو أي مفتاح API للعمل — كل شيء محلي."
echo " (اختياري) طبقات النماذج المحلية llama.cpp: راجع README.md قسم النماذج."
echo " (اختياري) الرؤية السحابية مطفأة افتراضياً — لا تفعّلها إلا وقت الحاجة."
echo "=========================================="
