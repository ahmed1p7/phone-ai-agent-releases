# معمارية إيكو v2 — البنية الكاملة (القسم 16 من المواصفة)

```
+===========================================================================+
|                  إيكو — العقل (Termux, Python — بلا مكتبات ثقيلة)          |
|                                                                           |
|  eiko.py (CLI ومحجّم الطبقات)                                              |
|    ├─ router.py (12.1): قرار التوجيه قبل كل مهمة                           |
|    │    م0 متبلورة/أداة (<50ms) → م1 قواعد+regex (<100ms)                 |
|    │    → م2 نموذج محلي → م3 سحابي (مطفأ افتراضياً)                       |
|    │                                                                       |
|    ├─ المستوى 0: _skill_fast_path                                          |
|    │    skills (جدول) + executor.run_program (AEP:                          |
|    │    preconditions → steps → fallback) بلا أي نموذج                    |
|    ├─ (أ) مهام محفوظة (tasks) — إعادة فورية                                |
|    ├─ (ب) planner.py (قواعد عربية + تقسيم الأوامر المركبة                  |
|    │        بـ«ثم/بعدين/وبعدها/وبعد») + compress_context (12.2)           |
|    ├─ tools/ (10): 16 أداة موحدة → run_tool (base.py) يمر عبر:             |
|    │        behavior_guard (13.2) → consent (13.1) → تنفيذ                 |
|    │        (Termux:API أو التطبيق) → سجلات (performance/                  |
|    │        episodic/audit)                                                |
|    ├─ (ج) local_models + llama-server (Qwen2.5-1.5B على 8081)             |
|    │        + tools_prompt (<500 token) في system prompt                   |
|    └─ (د/هـ) الرؤية السحابية/المحلية (محجوبة الحساس — عند الضرورة فقط)      |
|                                                                           |
|  daemon.py (الوكيل الدائم — 127.0.0.1:8090 بالرمز)                        |
|    ├─ POST /wake-command (نص/صوت من التطبيق) → run_task → رد صوتي (TTS)     |
|    └─ workers.py: عمال الخلفية كخيوط daemon:                              |
|         proactive_worker (11) — فحص الأنماط كل دقيقة + محفزات الإشعارات   |
|         scheduler_worker (11.4) — الأفعال المجدولة (HH:MM / كل N دقيقة)     |
|         decay_worker (9.3) — النسيان كل 6 ساعات                            |
|         dream_worker (9.4) — «الحلم» عند شاحن+WiFi+بطارية>50%              |
|                                                                           |
|  قاعدة البيانات (SQLite — tasks.db في /sdcard/Eiko):                      |
|    tasks | skills (7) | reflections (8) | working/episodic/                 |
|    semantic_memory (9) | consents (13.1) | behavior_rules (13.2) |         |
|    proactive_patterns + scheduled_actions (11)                             |
|                                                                           |
|  السجلات: logs/performance.log (كل الطبقات + البطارية)                     |
|           logs/audit.log (13.4 — كل استدعاء حساس)                          |
+===========================================================================+
          ↑ HTTP محلي 127.0.0.1:8080 — كل طلب بترويسة X-Eiko-Token
          | GET /ping /screen /apps /contacts /notifications /wake /logs
          | POST /action {tap,type,open_app,call,sms,open_url,wa_press_send,
          |        set_alarm,set_timer,media_control,play_media,
          |        open_settings_panel,torch,battery,clipboard_*}
+=========================================================================+
|            إيكو — اليد والعين (تطبيق أندرويد, Kotlin — A54/Android 14)   |
|  DeviceControlService (شجرة العناصر الكاملة + كل الإجراءات)               |
|  ToolActions.kt (10 — إجراءات أدوات الجهاز في التطبيق)                    |
|  WakeWordService (كلمة التنبيه «يا إيكو» → POST للوكيل)                   |
|  NotificationReaderService + ContactsProvider + ScreenCaptureService     |
|  ControlServer (NanoHTTPD — 127.0.0.1:8080) + TokenGate/AuthToken          |
+=========================================================================+
```

## تدفق أمر واحد («أرسل واتساب لأحمد: مرحبا» للمرة السادسة)

```
أمر → router (م0)
    → learning.abstract_skill → (send_whatsapp, {recipient,message})
    → جدول skills: متبلورة (5 نجاحات سابقة ≥ 90%)
    → executor.run_program (AEP بلا نموذج، 0 token، < 50ms):
         resolve_contact(أحمد) → resolved_number
         execute_whatsapp(number, message) → التطبيق عبر /action بالرمز
    → performance.log_run(layer="متبلورة", note="crystallized_skill")
    → episodic_memory + extract_facts (preferred_channel) → رد للمستخدم
```

## تدفق فشل وتعلّم (حلقة الانعكاس 8)

```
فشل خطوة → learning.record_reflection(سبب مصنّف: contact_not_found)
         → اقتراح بالقواعد: «اطلب الرقم من المستخدم»
         × 3 مرات متطابقة على نفس المهارة
         → auto_apply_reflections: أدرج خطوة resolve_contact_or_ask
           في execution_program + applied=1
         → فشل 3 مرات بعد التطبيق → quarantined=1
         → إدارة: --quarantined / --unquarantine <id>
```

## ملفات v2 الجديدة/المعدلة

| الملف | القسم | الدور |
|---|---|---|
| termux/learning.py | 7+8 | جدولا skills/reflections الموسعة + التبلور والعزل |
| termux/executor.py | 7.3 | run_program (AEP) بتعويض {{param}} وfallback |
| termux/memory_layers.py | 9 | الطبقات الثلاث + النسيان + الحلم + تفضيل القناة |
| termux/decay_worker.py / dream_worker.py | 9.3/9.4 | عمال النسيان والحلم |
| termux/tools/ (base/registry/وحدات) | 10 | 16 أداة موحدة + مطابقة الأوامر + prompt للنموذج |
| ToolActions.kt + حالات في DeviceControlService | 10 | أدوات التطبيق (منبه/وسائط/كشاف/حافظة/لوحات) |
| termux/consent.py / behavior_guard.py / audit.py | 13 | موافقة صريحة + حاجز سلوكي + تدقيق |
| termux/proactive.py + proactive_worker.py + scheduler_worker.py | 11 | الأنماط والإجراءات المجدولة |
| termux/router.py + planner.compress_context | 12 | التوجيه + ضغط السياق |
| termux/workers.py + daemon.py | 9/11 | تشغيل العمال داخل الوكيل الدائم |
| termux/config.json | 14/16 | كل المفاتيح الجديدة (features/routing/consent/…) |
| termux/test_v2.py | 15 | 37 فحصاً دون هاتف |
