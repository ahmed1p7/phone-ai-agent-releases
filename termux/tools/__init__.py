# -*- coding: utf-8 -*-
"""
v2 القسم 10 — طبقة أدوات الجهاز الموحدة (Termux:API + التطبيق).

قرار تصميمي (موثق في التقرير): المواصفة طلبت «مجلداً لكل أداة» — اعتمدنا
وحدة لكل نطاق أدوات (device/alarm/media/files/settings/notifications) بواجهة
موحدة واحدة (Tool) لأنها أبسط للتسجيل والفحص وقابلة للتوسيع لاحقاً إلى
مجلدات دون تغيير الواجهة.

كل طلب للتطبيق يمر بترويسة X-Eiko-Token عبر phone.py — لا استثناء (قيد 1).
كل استدعاء أداة يُسجل في episodic_memory (10.3) وبطبقة «أداة» في
logs/performance.log (نفس آلية performance.py — قيد 3).
"""
from tools.base import Tool, run_tool  # noqa: F401
