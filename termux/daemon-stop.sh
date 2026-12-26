#!/data/data/com.termux/files/usr/bin/sh
# M2 — زر «إيقاف إيكو» في الإشعار المثبت يستدعي هذا السكربت.
# بيئة أزرار الإشعار بلا PATH وبدون ~/.profile (توثيق termux-notification) —
# لذا نثبّت المسارات مطلقة ونحسب مجلدنا من $0.
export PATH="/data/data/com.termux/files/usr/bin:$PATH"
DIR="${0%/*}"
touch "$DIR/.eiko_stop" 2>/dev/null
termux-notification --id eiko_daemon --content "جارٍ إيقاف إيكو..." >/dev/null 2>&1
exit 0
