from ..ai.guide import get_article
from ..models import Course, Schedule, ScheduleRequest, ScheduleResult, Section, StudentRecord
from .checker import check_eligibility, check_schedule, history, overlap, probation


def minutes(value):
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


def time_issues(section, wishes):
    for meeting in section.meetings:
        if meeting.day in wishes.free_days:
            yield f"الشعبة {section.course_code} تتطلب الحضور يوم {meeting.day.value}"
        if wishes.earliest_start and meeting.start < minutes(wishes.earliest_start):
            yield f"الشعبة {section.course_code} تبدأ قبل {wishes.earliest_start}"
        if wishes.latest_end and meeting.end > minutes(wishes.latest_end):
            yield f"الشعبة {section.course_code} تنتهي بعد {wishes.latest_end}"


def build_schedules(
    request: ScheduleRequest, record: StudentRecord, catalog: list[Course],
    timetable: list[Section],
) -> ScheduleResult:
    hard, soft = request.conditions, request.preferences
    courses = {c.code: c for c in catalog}
    eligible = {e.course_code: e for e in check_eligibility(record, catalog, timetable)}
    passed, _, _ = history(record)

    def resolve(values):
        result = set()
        for value in values:
            key = value.strip().casefold()
            matches = [c.code for c in catalog if key == c.name.strip().casefold()]
            if key and not matches:
                matches = [c.code for c in catalog if key in c.name.casefold()]
            result.add(matches[0] if value not in courses and len(matches) == 1 else value)
        return result

    required, excluded = resolve(hard.wanted_courses), resolve(hard.avoided_courses)
    preferred, avoid = resolve(soft.wanted_courses), resolve(soft.avoided_courses)
    options = {}
    for s in timetable:
        code = s.course_code
        if (code in eligible and eligible[code].allowed and code not in excluded
                and s.credits == courses[code].credits and (s.seats is None or s.seats > 0)
                and not any(time_issues(s, hard))):
            options.setdefault(code, []).append(s)
    for code in sorted(required - options.keys()):
        why = eligible[code].reason if code in eligible and not eligible[code].allowed else (
            "لا توجد شعبة تطابق الشروط أو أن الاسم غير محدد")
        return ScheduleResult(schedules=[], message=f"تعذر تسجيل {code} لأن {why}")

    def penalty(s):
        return sorted(set(time_issues(s, soft)))

    for sections in options.values():
        sections.sort(key=lambda s: (len(penalty(s)), s.section_id))
    codes = sorted(options, key=lambda k: (k not in required, k not in preferred,
                                          k in avoid, len(options[k]), k))
    # Reachable credit totals for each suffix avoid exploring impossible loads.
    warning = probation(record)
    limit = 12 if warning else 18
    load_sources = [
        get_article(3, containing="لا يجوز أن يقل العبء"),
        get_article(5, containing="تسجيل 12 ساعة") if warning else
        get_article(4, containing="الحد الأعلى للعبء الدراسي للطالب غير الموضوع"),
    ]
    target = hard.target_hours if hard.target_hours is not None else soft.target_hours
    ceiling = limit if hard.target_hours is None else min(limit, hard.target_hours)
    if hard.target_hours is None and target is not None:
        ceiling = min(limit, max(12, target))
    reachable = [{0} for _ in range(len(codes) + 1)]
    for i in reversed(range(len(codes))):
        k = codes[i]
        reachable[i] = {v + courses[k].credits for v in reachable[i+1]}
        if k not in required:
            reachable[i].update(reachable[i+1])

    chosen = []
    results = []
    seen = set()
    available_hours = sum(courses[k].credits for k in options)

    def visit(i, left, difficult, needed, missed):
        if left not in reachable[i] or difficult < 0 or not needed.issubset(options):
            return
        if len(results) == 3 and len(missed) >= len(results[-1].unmet_preferences):
            return
        if i == len(codes):
            key = tuple((s.course_code, s.section_id) for s in chosen)
            if needed or key in seen or check_schedule(chosen, record, catalog, timetable):
                return
            seen.add(key)
            reasons = [f"{s.course_code} — {eligible[s.course_code].reason}" for s in chosen]
            articles = {9, 11}
            articles.update(eligible[s.course_code].source.article for s in chosen)
            results.append(Schedule(sections=list(chosen), total_hours=hours,
                                    reasons=reasons, unmet_preferences=missed,
                                    sources=load_sources + [get_article(n) for n in sorted(articles)]))
            results.sort(key=lambda r: len(r.unmet_preferences))
            del results[3:]
            return

        code = codes[i]
        course = courses[code]
        dependencies = set(course.corequisites) - passed
        selected = {s.course_code for s in chosen}
        if dependencies.isdisjoint(set(codes[:i]) - selected) and left >= course.credits:
            for section in options[code]:
                if any(overlap(section, old) for old in chosen):
                    continue
                chosen.append(section)
                extra = penalty(section)
                if code in avoid:
                    extra.append(f"أُدرجت {code} لاستكمال الساعات ضمن الشروط")
                visit(i+1, left-course.credits, difficult-int(course.difficulty >= 4),
                      (needed | dependencies) - selected - {code}, missed + extra)
                chosen.pop()
        if code not in required | needed:
            extra = [f"لم تتسع الخطة لمادة {code} ضمن الساعات والمواعيد"] if code in preferred else []
            visit(i+1, left, difficult, needed, missed + extra)

    unavailable = [f"{k} — " + (eligible[k].reason if k in eligible and not eligible[k].allowed
                                else "لا توجد شعبة مطابقة للشروط")
                   for k in sorted(preferred - options.keys())]
    for hours in sorted(reachable[0], reverse=True):
        if not 12 <= hours <= ceiling:
            continue
        visit(0, hours, 1 if warning else 2, required, unavailable)
        if results:
            message = None
            if target is not None and target != hours:
                if target > limit:
                    why = f"الحد الأعلى المسموح هو {limit} ساعة"
                    if warning:
                        why = "الإنذار الأكاديمي يفرض 12 ساعة بالضبط"
                elif target < hours:
                    why = "الحد الأدنى للعبء الدراسي 12 ساعة"
                elif hours == available_hours:
                    why = f"مجموع ساعات المواد المؤهلة ذات الشعب المطابقة للشروط هو {hours} فقط"
                else:
                    why = "لا توجد تركيبة أقرب ضمن المواعيد والمتطلبات وحد الصعوبة"
                message = f"المتاح {hours} ساعة والطلب {target} ساعة، لأن {why}."
            if soft.target_hours is not None and soft.target_hours != hours:
                explanation = message if target == soft.target_hours else (
                    f"لم تتحقق رغبة {soft.target_hours} ساعة بسبب شرط العبء الدراسي")
                for result in results:
                    result.unmet_preferences.append(explanation)
            return ScheduleResult(schedules=results, message=message)
    return ScheduleResult(schedules=[], message="لا توجد شعب تحقق الشروط والعبء الدراسي المسموح معًا.")
