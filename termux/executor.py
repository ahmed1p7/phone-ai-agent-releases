# -*- coding: utf-8 -*-
"""
التنفيذ بالعناصر (الخطوة 5) — قلب سرعة إيكو:
1) ابحث عن العنصر بالاسم/النص في شجرة الشاشة الحالية أولاً (الأدق).
2) الموقع النسبي (rel: نسبة الإحداثي من عرض/ارتفاع الشاشة) كـ fallback —
   يعمل حتى لو تغيّرت دقة الشاشة أو انزاح الواجهة قليلاً.
3) تحقق من نجاح كل خطوة: هل تغيّرت الشاشة / ظهر النص المتوقع بعدها.

لا يلتقط لقطة شاشة إطلاقاً — الشجرة كافية هنا (قاعدة السرعة رقم 1).
"""
import json
import time

from matcher import normalize
from matcher.fuzzy import similarity

# الحد الأدنى لاعتبار نص العنصر مطابقاً للاستعلام
_NODE_MATCH_MIN = 0.55


def _tree_nodes(screen):
    """قائمة عناصر الشجرة من أي صيغة (ui_tree المختصرة أو nodes الكاملة)"""
    if not screen:
        return []
    return screen.get("ui_tree") or screen.get("nodes") or []


def find_node(screen, query, min_score=_NODE_MATCH_MIN):
    """
    البحث في شجرة الشاشة عن عنصر نصه/وصفه/معرّفه يشبه الاستعلام.
    يرجع dict العنصر (فيه id والمركز c) أو None.
    الأفضلية: تطابق تام ثم احتواء ثم أعلى تشابه fuzzy.
    """
    if not query:
        return None
    nq = normalize(query)
    if not nq:
        return None
    best, best_score = None, 0.0
    for node in _tree_nodes(screen):
        for key in ("text", "desc", "res"):
            raw = node.get(key) or ""
            if not raw:
                continue
            nraw = normalize(raw)
            score = 0.0
            if nraw == nq:
                score = 1.0
            elif nq in nraw:
                score = 0.9
            else:
                score = similarity(query, raw)
            if score > best_score:
                best_score = score
                best = node
    return best if best_score >= min_score else None


def screen_texts(screen):
    """مجموعة نصوص الشاشة الحالية (للتحقق من تغيّر الشاشة)"""
    texts = set()
    for node in _tree_nodes(screen):
        for key in ("text", "desc"):
            t = node.get(key)
            if t:
                texts.add(normalize(t))
        if node.get("id") is not None:
            texts.add("id:{}".format(node.get("id")))
    return texts


def resolve_step(step, screen):
    """
    حل خطوة إلى (action, args) جاهزة للتنفيذ:
    - find_and_click: نبحث النص في الشجرة الحالية أولاً → click_node بالمعرف.
    - tap/long_click: نستخدم rel (الموقع النسبي) إن وجد → إحداثيات حالية.
    يرجع (None, None) إن تعذر الحل.
    """
    action = step.get("action", "")
    args = dict(step.get("args") or {})
    tree = _tree_nodes(screen)

    if action in ("find_and_click", "click_node"):
        query = args.get("text") or args.get("desc") or ""
        if action == "click_node" and args.get("id") is not None and any(
                n.get("id") == args.get("id") for n in tree):
            return "click_node", args
        node = find_node(screen, query)
        if node and node.get("id") is not None:
            return "click_node", {"id": node["id"]}
        return None, None  # النص غير موجود في الشجرة الحالية

    if action in ("tap", "long_click"):
        rel = step.get("rel")
        if rel and screen.get("size"):
            w, h = screen["size"]
            try:
                return action, {
                    "x": int(float(rel["rx"]) * w),
                    "y": int(float(rel["ry"]) * h),
                }
            except Exception:
                pass
        return action, args

    return action, args


def verify_step(before_screen, after_screen, expect=None):
    """
    التحقق من نجاح خطوة (بلا أي صورة — من الشجرتين فقط):
    - إن كان للخطوة نص متوقع بعدها: هل ظهر في الشاشة الجديدة؟
    - وإلا: هل تغيّرت الشاشة (نصوص/عناصر)؟
    """
    if expect:
        node = find_node(after_screen, expect, min_score=0.55)
        if node is not None:
            return True
    return screen_texts(before_screen) != screen_texts(after_screen)


def run_steps(steps, do_fn, screen_fn, delay_between=0.3, verbose=False):
    """
    تنفيذ قائمة خطوات مع التحقق من كل خطوة (المسار العام للطبقتين أ و ب).
    - do_fn(action, args) → dict نتيجة التنفيذ من التطبيق.
    - screen_fn() → شجرة الشاشة الحالية.
    يرجع (نجاح_كلي, الخطوات_المنفذة, أسباب_الفشل).
    """
    executed = []
    failures = []
    for i, step in enumerate(steps):
        action = step.get("action", "")
        wait_after = step.get("wait_after", 0)

        before = None
        try:
            before = screen_fn()
        except Exception:
            pass

        r_action, r_args = resolve_step(step, before or {})
        if r_action is None:
            failures.append("خطوة {}: لم يُوجد العنصر «{}» في الشجرة".format(
                i + 1, step.get("args", {}).get("text", "")))
            break

        if r_action == "screenshot":
            # مسموحة فقط لأن المستخدم طلبها صراحة في planner
            res = do_fn(r_action, r_args)
            executed.append({"action": r_action, "args": r_args})
            if not res.get("ok"):
                failures.append("خطوة {}: فشل الالتقاط: {}".format(i + 1, res.get("error")))
            continue

        res = do_fn(r_action, r_args)
        executed.append({"action": r_action, "args": r_args})
        if not res.get("ok"):
            failures.append("خطوة {}: فشل تنفيذ {} — {}".format(
                i + 1, r_action, res.get("error", "")))
            break

        if wait_after:
            time.sleep(min(wait_after / 1000.0, 2.0))

        # تحقق الخطوة: الشاشة الجديدة
        try:
            after = screen_fn()
        except Exception:
            after = None
        verified = False
        if before is not None and after is not None:
            try:
                verified = verify_step(before, after, step.get("expect_next"))
            except Exception:
                verified = False
        executed[-1]["verified"] = bool(verified)
        if verbose:
            print("    [خطوة {}] {} {} → {} {}".format(
                i + 1, r_action, r_args,
                "نجاح" if res.get("ok") else "فشل",
                "(مُتحقق)" if verified else "(غير مُتحقق)"))
        if delay_between:
            time.sleep(delay_between)

    ok = not failures
    return ok, executed, failures


def run_saved(task, do_fn, screen_fn, verbose=False):
    """
    إعادة مهمة محفوظة (الطبقة أ — يجب أن تكون فورية):
    كل خطوة تُحل نصياً أولاً ثم بالموقع النسبي — مع تحقق كل خطوة.
    يرجع (نجاح, الخطوات المنفذة, أسباب الفشل).
    """
    return run_steps(task.get("actions", []), do_fn, screen_fn,
                     delay_between=0.2, verbose=verbose)


# ================= v2 القسم 7.3 — برامج التنفيذ الوكيلية (AEP) =================

def _substitute(value, context):
    """تعويض قوالب {{المفتاح}} من سياق المعاملات (قيم نصية فقط)."""
    if isinstance(value, str):
        out = value
        for k, v in (context or {}).items():
            out = out.replace("{{" + str(k) + "}}", str(v if v is not None else ""))
        return out
    if isinstance(value, dict):
        return {k: _substitute(v, context) for k, v in value.items()}
    if isinstance(value, list):
        return [_substitute(v, context) for v in value]
    return value


def _resolve_app_name(name, do_fn):
    """مطابقة اسم تطبيق حر (عربي/إنجليزي) إلى حزمة عبر قائمة تطبيقات الهاتف."""
    try:
        import phone
        import planner
        res = phone.apps()
        apps = res.get("apps", []) if res.get("ok") else []
        pkg = planner._match_app(str(name), apps)
        return pkg
    except Exception:
        return None


def run_program(program, context, do_fn, screen_fn=None, verbose=False,
                 delay_between=0.2):
    """
    تنفيذ برنامج وكيلي (AEP — القسم 7.3):
    program = {preconditions, steps[{action,args,on_failure}], fallback}
    context = معاملات الأمر الحالي (يُعوّض منها {{المفتاح}}).
    الإجراءات الوكيلية (resolve_contact/execute_*) تمر عبر deep_links محلياً،
    وأي إجراء آخر يمر كما هو إلى do_fn (نفس مسار الشجرة/التطبيق).
    delay_between: مهلة بين الخطوات (0 للطبقة 0 — هدف < 50ms).
    يرجع (نجاح, الخطوات المنفذة, الملخص, طلب_مسار_بديل).
    """
    import time as _t
    program = program or {}
    steps = program.get("steps") or []
    executed = []
    summary_parts = []
    for i, step in enumerate(steps):
        action = str(step.get("action", ""))
        args = _substitute(step.get("args") or {}, context or {})
        on_failure = str(step.get("on_failure", "fail"))

        if action in ("resolve_contact", "resolve_contact_or_ask"):
            try:
                import deep_links
                name = args.get("name", "")
                number, question = deep_links._resolve_number(name, _phone_mod())
            except Exception as e:
                number, question = None, "تعذر البحث في جهات الاتصال: {}".format(e)
            if number is None:
                if action == "resolve_contact_or_ask":
                    return False, executed, "تواصل غير موجود — اسأل المستخدم: " + str(question), False
                if on_failure == "fail":
                    return False, executed, "فشل حل جهة الاتصال: {}".format(question), \
                        str(program.get("fallback", "")) == "tree"
            else:
                context = dict(context or {})
                context["resolved_number"] = number
            continue

        if action == "ensure_permission":
            # فحص تجريبي: الأذونات الحقيقية تُرفض في التطبيق برسالة واضحة (قيد 4)
            # هنا نسجل فقط أن البرنامج تعلّم طلب الإذن — الشاشة/الرفض يُعالج عند التنفيذ.
            summary_parts.append("تحقق من الإذن قبل التنفيذ")
            continue

        if action == "ensure_deep_link":
            summary_parts.append("استُخدم رابط عميق بدل النقر")
            continue

        if action == "execute_call":
            try:
                import deep_links
                res = deep_links.execute_call(args.get("number", ""), _phone_mod())
            except Exception as e:
                res = {"ok": False, "error": str(e)}
        elif action == "execute_whatsapp":
            try:
                import deep_links
                res = deep_links.execute_whatsapp(args.get("number", ""),
                                                  args.get("message", ""), _phone_mod())
            except Exception as e:
                res = {"ok": False, "error": str(e)}
        elif action == "execute_sms":
            try:
                import deep_links
                res = deep_links.execute_sms(args.get("number", ""),
                                             args.get("message", ""), _phone_mod())
            except Exception as e:
                res = {"ok": False, "error": str(e)}
        elif action == "execute_open_app":
            pkg = _resolve_app_name(args.get("name", ""), do_fn)
            if not pkg:
                res = {"ok": False, "error": "لم أجد تطبيقاً بالاسم: {}".format(args.get("name", ""))}
            else:
                res = do_fn("open_app", {"app": pkg})
        elif action == "execute_open_url":
            try:
                import deep_links
                res = deep_links.execute_open_url(args.get("url", ""), _phone_mod())
            except Exception as e:
                res = {"ok": False, "error": str(e)}
        elif action == "execute_share_text":
            try:
                import deep_links
                res = deep_links.execute_share_text(args.get("text", ""), _phone_mod())
            except Exception as e:
                res = {"ok": False, "error": str(e)}
        else:
            res = do_fn(action, args)

        executed.append({"action": action, "args": args})
        if verbose:
            print("    [AEP {}] {} {} → {}".format(
                i + 1, action, json.dumps(args, ensure_ascii=False),
                "نجاح" if res.get("ok") else "فشل: " + str(res.get("error", ""))))
        if not res.get("ok"):
            if on_failure == "continue":
                summary_parts.append("تخطيت خطوة فاشلة: {}".format(res.get("error", "")))
                continue
            fallback = str(program.get("fallback", "")) == "tree"
            return False, executed, "فشل خطوة «{}»: {}".format(action, res.get("error", "")), fallback
        summary_parts.append(str(res.get("detail", action + " تم")))
        if delay_between:
            _t.sleep(delay_between)

    return True, executed, "؛ ".join(summary_parts) or "اكتمل البرنامج", False


def _phone_mod():
    """وحدة الهاتف المستعملة في خطوات AEP (قابلة للاستبدال في الاختبارات)."""
    import phone
    return phone
