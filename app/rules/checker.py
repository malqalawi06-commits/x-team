from itertools import combinations

from ..ai.guide import get_article
from ..models import Course, CourseStatus, Eligibility, Section, StudentRecord, Violation
from .totals import POINTS, outcomes


def overlap(a, b):
    return any(x.day == y.day and x.start < y.end and y.start < x.end
               for x in a.meetings for y in b.meetings)


def probation(record):
    return record.on_probation or (record.gpa is not None and record.gpa < 2)


def history(record):
    grades = outcomes(record)
    passed = {code for code, (grade, _) in grades.items() if grade != "F"}
    active = {row.code for row in record.courses if row.status == CourseStatus.IN_PROGRESS}
    blocked = {code for code in passed
               if grades[code][0] == "P" or POINTS[grades[code][0]] > POINTS["C"]}
    for group in record.requirements:
        credits = sum(grades[c][1] for c in passed.intersection(group.course_codes))
        # Printed totals can include ongoing courses. Remove their hours
        # when testing whether the student has already completed the group.
        ongoing = {row.code: row.credits for row in record.courses
                   if row.code in active and row.code in group.course_codes}
        if max(credits, group.printed_hours - sum(ongoing.values())) >= group.required_hours:
            blocked.update(set(group.course_codes) - passed)
    return passed, active, blocked


def missing(course, record, passed, active):
    if record.completed_hours < course.min_completed_hours:
        yield f"يلزم إنجاز {course.min_completed_hours} ساعة"
    for code in course.prerequisites:
        if code not in passed | active:
            yield f"لم تنجح في المتطلب {code}"


def check_schedule(
    sections: list[Section], record: StudentRecord, catalog: list[Course],
    timetable: list[Section], advisor_approved: bool = False,
) -> list[Violation]:
    courses = {c.code: c for c in catalog}
    passed, active, blocked = history(record)
    codes = {s.course_code for s in sections}
    hours = sum(s.credits for s in sections)
    warning = probation(record)
    errors = []

    def reject(rule, article, message, *affected):
        errors.append(Violation(rule=rule, message=message, course_codes=list(affected),
                                source=get_article(article)))

    # No graduation flag exists. Require evidence that all remaining groups fit.
    remaining = sum(max(0, g.required_hours - g.printed_hours) for g in record.requirements)
    graduating = (record.requirements and remaining == hours > 0 and not warning
                  and record.completed_hours + hours >= 132
                  and all(sum(s.credits for s in sections if s.course_code in g.course_codes)
                          >= g.required_hours - g.printed_hours for g in record.requirements))
    if hours < 12 and not graduating:
        reject("R4", 3, "الحد الأدنى 12 ساعة")
    limit = 12 if warning else 21 if advisor_approved and (record.gpa or 0) >= 3 else 18
    if hours > limit:
        reject("R4", 5 if warning else 4, f"تجاوزت الحد الأعلى المسموح وهو {limit} ساعة")
    for code in sorted(codes):
        c = courses.get(code)
        if not c:
            reject("R6", 8, "المادة غير معروفة في الكتالوج", code)
            continue
        for reason in missing(c, record, passed, active):
            reject("R1", 6, reason, code)
        for other in sorted(set(c.corequisites) - passed - codes):
            reject("R2", 7, f"يلزم تسجيل المتزامن {other}", code, other)
        if code in blocked or code in active:
            reject("R7", 12 if code in passed else 17, "المادة مجتازة أو قيد الدراسة أو المتطلب مكتمل", code)
    seen = set()
    for section in sections:
        code = section.course_code
        if section not in timetable or (code in courses and section.credits != courses[code].credits):
            reject("R6", 8, "الشعبة غير مطروحة بهذه البيانات", code)
        if section.seats is not None and section.seats <= 0:
            reject("R5", 10, "الشعبة ممتلئة", code)
        if code in seen:
            reject("R8", 10, "تكرار شعبة لنفس المادة", code)
        seen.add(code)
    for a, b in combinations(sections, 2):
        if overlap(a, b):
            reject("R3", 9, "تعارض مواعيد الشعب", a.course_code, b.course_code)
    hard = sorted(code for code in codes if code in courses and courses[code].difficulty >= 4)
    if len(hard) > (1 if warning else 2):
        reject("R9", 11, "تجاوز عدد المواد الصعبة المسموح", *hard)
    return sorted(errors, key=lambda e: e.rule)


def check_eligibility(
    record: StudentRecord, catalog: list[Course], timetable: list[Section]
) -> list[Eligibility]:
    passed, active, blocked = history(record)
    results = {}
    for c in catalog:
        offered = [s for s in timetable if s.course_code == c.code]
        aliases = {s.course_code: s.credits for s in timetable
                   if s.course_code != c.code and s.name.strip() == c.name.strip()}
        pending = sorted(set(c.prerequisites) & active - passed)
        issues = [(6, msg) for msg in missing(c, record, passed, active)]
        if c.code in blocked:
            issues.append((12, "اجتزت المادة ولا تجوز إعادتها") if c.code in passed
                          else (17, "اكتملت ساعات المجموعة في الخطة"))
        if c.code in active:
            issues.append((17, "المادة قيد الدراسة"))
        matches = [s for s in offered if s.credits == c.credits]
        if not matches:
            issues.append((8, "غير مطروحة بنفس الرمز والساعات"))
        elif all(s.seats is not None and s.seats <= 0 for s in matches):
            issues.append((10, "كل الشعب ممتلئة"))
        article = issues[0][0] if issues else 6 if pending else 8
        reason = "، ".join(msg for _, msg in issues) or (
            "بشرط النجاح في " + "، ".join(pending) if pending else "مطروحة ومستوفية للمتطلبات")
        for code, hours in sorted(aliases.items()):
            reason += f". نفس الاسم برمز {code} ({hours} ساعات مقابل {c.credits})، تحقق من المعادلة"
        results[c.code] = Eligibility(course_code=c.code, allowed=not issues,
                                      conditional=bool(pending and not issues),
                                      offered_as=sorted(aliases), reason=reason,
                                      source=get_article(article))

    # Propagate failures and conditional prerequisites through linked labs, including cycles.
    changed = True
    while changed:
        changed = False
        for c in catalog:
            item = results[c.code]
            if not item.allowed:
                continue
            for other in sorted(set(c.corequisites) - passed):
                partner = results.get(other)
                if not partner or not partner.allowed:
                    item.allowed = item.conditional = False
                    item.reason = f"المتزامن {other} غير متاح" + (f" لأن {partner.reason}" if partner else "")
                    item.source = get_article(7)
                    changed = True
                    break
                if partner.conditional and not item.conditional:
                    item.conditional = changed = True
                    item.reason += f"، بشرط استيفاء متطلبات {other}"
                    item.source = get_article(7)
    for c in catalog:
        needed = sorted(set(c.corequisites) - passed)
        if needed and results[c.code].allowed:
            results[c.code].reason += "، مع تسجيل " + "، ".join(needed)
            if not results[c.code].conditional:
                results[c.code].source = get_article(7)
    return list(results.values())
