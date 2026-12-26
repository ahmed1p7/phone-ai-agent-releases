#!/data/data/com.termux/files/usr/bin/bash
# =============================================================================
# M2 — مشرف الوكيل الدائم لإيكو (يُشغَّل بـ: python eiko.py --daemon-start)
#
# يمسك هذا السكربت:
#   1) قفل الإيقاظ (termux-wake-lock) — لا ينام المعالج فينام الوكيل.
#   2) إشعاراً مثبتاً (pin) فيه زر «إيقاف إيكو».
#   3) حلقة إعادة تشغيل بتهدئة صاعدة إن انهجرت عملية بايثون (بلا دوران هست).
#   4) تدوير سجل ~/eiko-daemon.log عند 200KB.
#
# لا يُشغَّل مرتين: python eiko.py --daemon-start يتحقق قبل الإطلاق.
# الإيقاف: python eiko.py --daemon-stop أو زر الإيقاف في الإشعار.
# =============================================================================
set -u
DIR="$(cd "$(dirname "$0")" && pwd)"
STOP_FILE="$DIR/.eiko_stop"
PID_FILE="$DIR/.daemon.pid"
LOG="$HOME/eiko-daemon.log"

PY="$(command -v python || command -v python3 || echo python)"
NOTIFY="$(command -v termux-notification || true)"
LOCK="$(command -v termux-wake-lock || true)"
UNLOCK="$(command -v termux-wake-unlock || true)"

cleanup() {
  [ -n "$NOTIFY" ] && "$NOTIFY" --id eiko_daemon --content "أُوقف وكيل إيكو" >/dev/null 2>&1
  [ -n "$UNLOCK" ] && "$UNLOCK" >/dev/null 2>&1
  rm -f "$PID_FILE" 2>/dev/null
}
trap 'cleanup; exit 0' TERM INT

rm -f "$STOP_FILE"

# قفل الإيقاظ + الإشعار المثبت مع زر الإيقاف (المسارات مطلقة لأن بيئة أزرار
# الإشعار بلا PATH — انظر توثيق termux-notification --help-actions)
[ -n "$LOCK" ] && "$LOCK" >/dev/null 2>&1
if [ -n "$NOTIFY" ]; then
  "$NOTIFY" --id eiko_daemon --ongoing --priority low \
    --title "إيكو يعمل في الخلفية" \
    --content "الوكيل الدائم جاهز — يستقبل أوامرك عبر كلمة التنبيه" \
    --button1 "إيقاف إيكو" --button1-action "$DIR/daemon-stop.sh" \
    >/dev/null 2>&1 || true
fi

echo "$$" > "$PID_FILE"

# تهدئة إعادة التشغيل: تبدأ 5 ثوان وتتضاعف حتى ساعة، وتُصفَّر بعد تشغيل سليم
DELAY=5
while true; do
  [ -f "$STOP_FILE" ] && { rm -f "$STOP_FILE"; break; }
  START=$(date +%s)
  cd "$DIR" && "$PY" eiko.py --daemon >> "$LOG" 2>&1
  RAN=$(( $(date +%s) - START ))
  [ -f "$STOP_FILE" ] && { rm -f "$STOP_FILE"; break; }
  DELAY=$(( DELAY * 2 )); [ "$DELAY" -gt 3600 ] && DELAY=3600
  [ "$RAN" -ge 120 ] && DELAY=5
  # تدوير السجل عند 200KB
  [ -f "$LOG" ] && [ "$(wc -c < "$LOG")" -gt 200000 ] && {
    tail -n 200 "$LOG" > "$LOG.t" 2>/dev/null && mv "$LOG.t" "$LOG"
  }
  echo "[daemon] أُعيد التشغيل بعد ${RAN}s — تهدئة ${DELAY}s" >> "$LOG"
  sleep "$DELAY"
done

cleanup
exit 0
