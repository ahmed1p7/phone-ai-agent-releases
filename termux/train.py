#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
نقطة أوامر التدريب في إيكو (الخطوة 3) — من جذر مجلد termux:
    python train.py demo <اسم_المهمة>       وضع العرض: تعليم خطوة خطوة
    python train.py intensive               إعادة كل مهمة 10 مرات وقياس النجاح
    python train.py stats                   إحصائيات التدريب
    python train.py failures                أسماء المهام الفاشلة
(التنفيذ الفعلي في حزمة training/ — هذا غلاف يسهل الأمر من الجذر.)
"""
from training import train

if __name__ == "__main__":
    train.main()
