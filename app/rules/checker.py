"""The nine registration rules. Plain Python: no AI is involved."""
from itertools import combinations

from ..ai.guide import get_article
from ..i18n import ar_hours, listed, tr
from ..models import (Course, CourseStatus, Eligibility, RuleCheck, Section, Source,
                      StudentRecord, Violation)
from .totals import POINTS, outcomes

MIN_HOURS, MAX_HOURS, OVERLOAD_HOURS, PROBATION_HOURS = 12, 18, 21, 12
OVERLOAD_GPA = 3.0
HARD = 4  # difficulty 4 and 5
GRADUATION_HOURS = 132


def cite(number: int, containing: str = "") -> Source:
    """The exact sentence, or the whole article if the guide was reworded."""
    try:
        return get_article(number, containing)
    except KeyError:
        return get_article(number)


SOURCES = {
    "R1": (6, "قبل أن ينجح في متطلبها"), "R2": (7, "يجب تسجيل المتطلب المتزامن"),
    "R3": (9, "ولو بدقيقة"), "R5": (10, "اكتملت سعتها"), "R6": (8, "غير مطروحة"),
    "R7": (12, "بتقدير C أو أعلى"), "R8": (10, "أكثر من شعبة"),
}


def overlap(a, b):
    return any(x.day == y.day and x.start < y.end and y.start < x.end
               for x in a.meetings for y in b.meetings)


def probation(record):
    return record.on_probation or (record.gpa is not None and record.gpa < 2)


def can_overload(record):
    return not probation(record) and (record.gpa or 0) >= OVERLOAD_GPA


def _groups(record, grades, active):
    """Each requirement group with the hours still needed in it.

    Printed hours can include courses in progress. Those are not completed yet.
    """
    for group in record.requirements:
        codes = set(group.course_codes)
        earned = sum(hours for code, (grade, hours) in grades.items()
                     if code in codes and grade != "F")
        ongoing = sum({r.code: r.credits for r in record.courses
                       if r.code in active and r.code in codes}.values())
        yield group, group.required_hours - max(earned, group.printed_hours - ongoing)


def history(record):
    """(passed, in progress, may not be registered) as sets of codes."""
    grades = outcomes(record)
    passed = {code for code, (grade, _) in grades.items() if grade != "F"}
    active = {row.code for row in record.courses if row.status == CourseStatus.IN_PROGRESS}
    blocked = {code for code in passed
               if grades[code][0] == "P" or POINTS[grades[code][0]] >= POINTS["C"]}
    for group, left in _groups(record, grades, active):
        if left <= 0:
            blocked.update(set(group.course_codes) - passed)
    return passed, active, blocked


def extra_electives(codes, record, courses):
    """A course that a requirement group does not need once the others are taken."""
    grades = outcomes(record)
    active = {row.code for row in record.courses if row.status == CourseStatus.IN_PROGRESS}
    for group, left in _groups(record, grades, active):
        chosen = [c for c in codes if c in group.course_codes and c in courses
                  and grades.get(c, ("F",))[0] == "F"]
        hours = [courses[c].credits for c in chosen]
        if len(chosen) > 1 and sum(hours) - min(hours) >= left:
            return group, sorted(chosen)
    return None


def graduating_hours(record) -> int | None:
    """The hours left to graduate, if the plan's groups prove it. Else None."""
    if not record.requirements or probation(record):
        return None
    remaining = sum(max(0, g.required_hours - g.printed_hours) for g in record.requirements)
    enough = record.completed_hours + remaining >= GRADUATION_HOURS
    return remaining if remaining and enough else None


def _covers_groups(sections, record):
    return all(sum(s.credits for s in sections if s.course_code in g.course_codes)
               >= g.required_hours - g.printed_hours for g in record.requirements)


def missing(course, record, passed, active, name):
    """What the student still lacks for this course, as (kind, message, source)."""
    if record.completed_hours < course.min_completed_hours:
        yield "hours", tr(
            f"تحتاج إلى إنجاز {ar_hours(course.min_completed_hours)}، وأنجزت {record.completed_hours}",
            f"Needs {course.min_completed_hours} completed hours. You have "
            f"{record.completed_hours}"), cite(*SOURCES["R1"])
    grades = outcomes(record)
    for code in course.prerequisites:
        if code in passed | active:
            continue
        failed = grades.get(code, ("",))[0] == "F"
        yield "prerequisite", tr(
            f"المتطلب السابق {name(code)} " + ("رسبت فيه" if failed else "لم تجتزه بعد"),
            f"Prerequisite {name(code)} " + ("was failed" if failed else "is not passed yet"),
        ), cite(*SOURCES["R1"])


def _namer(catalog, timetable):
    names = {s.course_code: s.name for s in timetable} | {c.code: c.name for c in catalog}
    return lambda code: f"«{names[code]}»" if names.get(code) else f"({code})"


def check_schedule(
    sections: list[Section], record: StudentRecord, catalog: list[Course],
    timetable: list[Section], advisor_approved: bool = False,
) -> list[Violation]:
    """Every rule the sections break. An empty list means a valid schedule."""
    courses = {c.code: c for c in catalog}
    name = _namer(catalog, timetable)
    passed, active, blocked = history(record)
    codes = {s.course_code for s in sections}
    hours = sum(s.credits for s in sections)
    warning = probation(record)
    errors = []

    def reject(rule, message, *affected, source=None):
        errors.append(Violation(rule=rule, message=message, course_codes=list(affected),
                                source=source or cite(*SOURCES[rule])))

    graduating = (graduating_hours(record) == hours > 0 and _covers_groups(sections, record))
    if hours < MIN_HOURS and not graduating:
        reject("R4", tr(f"المجموع {ar_hours(hours)}، والحد الأدنى {MIN_HOURS}",
                        f"The total is {hours} hours. The minimum is {MIN_HOURS}"),
               source=cite(3, "لا يجوز أن يقل"))
    if warning:
        limit, source = PROBATION_HOURS, cite(5, "كحد أقصى")
    elif can_overload(record):
        limit, source = (OVERLOAD_HOURS, cite(4, "21 ساعة")) if advisor_approved else (
            MAX_HOURS, cite(4, "إلا بموافقة"))
    else:
        limit, source = MAX_HOURS, cite(4, "الحد الأعلى للعبء الدراسي للطالب غير")
    if hours > limit:
        reject("R4", tr(f"المجموع {ar_hours(hours)}، والحد الأعلى لك {limit}",
                        f"The total is {hours} hours. Your maximum is {limit}"), source=source)

    for code in sorted(codes):
        course = courses.get(code)
        if not course:
            reject("R6", tr(f"{name(code)} غير موجودة في فهرس المواد",
                            f"{name(code)} is not in the course catalog"), code)
            continue
        for _, message, source in missing(course, record, passed, active, name):
            reject("R1", f"{name(code)}: {message}", code, source=source)
        for other in sorted(set(course.corequisites) - passed - active - codes):
            reject("R2", tr(f"{name(code)} تحتاج تسجيل {name(other)} معها",
                            f"{name(code)} must be taken together with {name(other)}"),
                   code, other)
        if code in blocked or code in active:
            reject("R7", tr(f"{name(code)} مجتازة أو قيد الدراسة أو غير مطلوبة في خطتك",
                            f"{name(code)} is passed, in progress or not needed in your plan"),
                   code)
    if extra := extra_electives(codes, record, courses):
        group, chosen = extra
        reject("R7", tr(f"مواد أكثر من المطلوب في مجموعة «{group.name}»",
                        f"More courses than the group «{group.name}» needs"), *chosen)

    seen = set()
    for section in sections:
        code = section.course_code
        if section not in timetable or (code in courses
                                        and section.credits != courses[code].credits):
            reject("R6", tr(f"شعبة {name(code)} غير مطروحة بهذه البيانات",
                            f"This section of {name(code)} is not offered"), code)
        if section.seats is not None and section.seats <= 0:
            reject("R5", tr(f"شعبة {name(code)} ممتلئة",
                            f"The section of {name(code)} is full"), code)
        if code in seen:
            reject("R8", tr(f"أكثر من شعبة للمادة {name(code)}",
                            f"More than one section of {name(code)}"), code)
        seen.add(code)
    for a, b in combinations(sections, 2):
        if overlap(a, b):
            reject("R3", tr(f"تعارض بين {name(a.course_code)} و{name(b.course_code)}",
                            f"{name(a.course_code)} overlaps {name(b.course_code)}"),
                   a.course_code, b.course_code)
    hard = sorted(c for c in codes if c in courses and courses[c].difficulty >= HARD)
    if len(hard) > max_hard(record):
        reject("R9", tr(f"{len(hard)} مواد صعبة، والمسموح لك {max_hard(record)}",
                        f"{len(hard)} difficult courses. You may take {max_hard(record)}"),
               *hard, source=_hard_source(record))
    return sorted(errors, key=lambda e: e.rule)


def max_hard(record):
    return 1 if probation(record) else 2


def _hard_source(record):
    return cite(11, "أكثر من مادة واحدة") if probation(record) else cite(11, "أكثر من مادتين")


def check_eligibility(
    record: StudentRecord, catalog: list[Course], timetable: list[Section]
) -> list[Eligibility]:
    """Every catalog course: allowed, allowed on a condition, or not, and why."""
    passed, active, blocked = history(record)
    grades = outcomes(record)
    name = _namer(catalog, timetable)
    results = {}
    for c in catalog:
        aliases = {s.course_code: s.credits for s in timetable
                   if s.course_code != c.code and s.name.strip() == c.name.strip()}
        issues = []
        if c.code in passed and c.code in blocked:
            grade = grades[c.code][0]
            shown = "" if grade == "P" else tr(f" بتقدير {grade}", f" with {grade}")
            issues.append(("completed", tr(f"اجتزتها{shown}", f"Already passed{shown}"),
                           cite(*SOURCES["R7"])))
        elif c.code in active:
            issues.append(("in_progress", tr("تدرسها حاليًا", "You are taking it now"), None))
        elif c.code in blocked:
            issues.append(("not_needed", tr(
                "أكملت ساعات هذه المجموعة في خطتك، فلا حاجة لمواد إضافية منها",
                "Your plan already has all the hours it needs from this group"), None))
        issues += missing(c, record, passed, active, name)
        offered = [s for s in timetable if s.course_code == c.code and s.credits == c.credits]
        if not offered:
            issues.append(("not_offered", tr("غير مطروحة هذا الفصل", "Not offered this semester"),
                           cite(*SOURCES["R6"])))
        elif all(s.seats is not None and s.seats <= 0 for s in offered):
            issues.append(("full", tr("كل شعبها ممتلئة", "Every section is full"),
                           cite(*SOURCES["R5"])))

        waiting = sorted((set(c.prerequisites) | set(c.corequisites)) & active - passed)
        if issues:
            kind, _, source = issues[0]
            reason = tr("، ", ". ").join(message for _, message, _ in issues)
        elif waiting:
            kind, source = "conditional", cite(*SOURCES["R1"])
            reason = tr(f"بشرط نجاحك في {listed(map(name, waiting))} التي تدرسها حاليًا",
                        f"Only if you pass {listed(map(name, waiting))}, which you are taking now")
        elif c.code in passed:
            kind, source = "eligible", cite(12, "أقل من C")
            reason = tr(f"نجحت بتقدير {grades[c.code][0]}، ويمكنك إعادتها لتحسينه",
                        f"You passed with {grades[c.code][0]} and may repeat it to improve")
        elif c.prerequisites:
            kind, source = "eligible", cite(6, "إذا حصل فيه على تقدير D")
            reason = tr(f"اجتزت المتطلب السابق {listed(map(name, c.prerequisites))}",
                        f"You passed the prerequisite {listed(map(name, c.prerequisites))}")
        elif c.min_completed_hours:
            kind, source = "eligible", cite(*SOURCES["R6"])
            reason = tr(f"أنجزت {ar_hours(record.completed_hours)}، والمطلوب {c.min_completed_hours}",
                        f"You completed {record.completed_hours} hours. It needs "
                        f"{c.min_completed_hours}")
        else:
            kind, source = "eligible", cite(*SOURCES["R6"])
            reason = tr("مطروحة هذا الفصل ولا تحتاج متطلبًا سابقًا",
                        "Offered this semester with no prerequisite")
        if aliases and c.code not in passed | active:
            shown = listed(tr(f"{code} ({hours} ساعات)", f"{code} ({hours} hours)")
                           for code, hours in sorted(aliases.items()))
            reason += tr(f". مطروحة مادة بنفس الاسم برمز آخر: {shown}، وهذه {c.credits}. "
                         "اسأل دائرة التسجيل إن كانت معادلة لها",
                         f". A course with the same name is offered under another code: {shown}. "
                         f"This one has {c.credits}. Ask the registration office if it counts")
        results[c.code] = Eligibility(
            course_code=c.code, allowed=not issues, kind=kind, waiting_on=waiting,
            conditional=kind == "conditional", offered_as=sorted(aliases), reason=reason,
            source=source)

    # A course is only possible if the courses it must be taken with are possible.
    changed = True
    while changed:
        changed = False
        for c in catalog:
            item = results[c.code]
            if not item.allowed:
                continue
            item.together = sorted(set(c.corequisites) - passed - active)
            for other in item.together:
                partner = results.get(other)
                if not partner or not partner.allowed:
                    why = f": {partner.reason}" if partner else ""
                    item.allowed = item.conditional = False
                    item.kind, item.source = "corequisite", cite(*SOURCES["R2"])
                    item.reason = tr(f"يجب أخذها مع {name(other)}، وهي غير متاحة لك{why}",
                                     f"Must be taken with {name(other)}, which you cannot "
                                     f"take{why}")
                    changed = True
                    break
                if partner.conditional and not item.conditional:
                    item.conditional = changed = True
                    item.kind, item.waiting_on = "conditional", partner.waiting_on
                    item.reason = tr(f"تؤخذ مع {name(other)}، وهي مشروطة: {partner.reason}",
                                     f"Taken with {name(other)}, which is conditional: "
                                     f"{partner.reason}")
                    item.source = cite(*SOURCES["R2"])
    for item in results.values():
        if item.allowed and item.together:
            item.reason += tr(f". تُسجَّل مع {listed(map(name, item.together))}",
                              f". Taken together with {listed(map(name, item.together))}")
    return list(results.values())


def rule_report(
    sections: list[Section], record: StudentRecord, catalog: list[Course],
    timetable: list[Section],
) -> list[RuleCheck]:
    """The nine rules one by one, for the final review."""
    broken: dict[str, list[Violation]] = {}
    for error in check_schedule(sections, record, catalog, timetable, advisor_approved=True):
        broken.setdefault(error.rule, []).append(error)
    name = _namer(catalog, timetable)
    eligible = {e.course_code: e for e in check_eligibility(record, catalog, timetable)}
    codes = [s.course_code for s in sections]
    hours = sum(s.credits for s in sections)
    hard = sum(c.difficulty >= HARD for c in catalog if c.code in codes)
    waiting = sorted({w for c in codes if c in eligible for w in eligible[c].waiting_on})
    unknown = [name(s.course_code) for s in sections if s.seats is None]
    if probation(record):
        load = cite(5, "كحد أقصى")
    elif hours > MAX_HOURS:
        load = cite(4, "إلا بموافقة")
    elif hours < MIN_HOURS:
        load = cite(3, "المتوقع تخرجه")
    else:
        load = cite(4, "الحد الأعلى للعبء الدراسي للطالب غير")
    lines = [
        ("R1", tr("المتطلبات السابقة", "Prerequisites"),
         tr(f"مشروط بنجاحك في {listed(map(name, waiting))}",
            f"Depends on passing {listed(map(name, waiting))}") if waiting else "",
         tr("كل المتطلبات السابقة مجتازة", "Every prerequisite is passed")),
        ("R2", tr("المتطلبات المتزامنة", "Corequisites"), "",
         tr("كل متزامن مجتاز أو في الجدول نفسه",
            "Each corequisite is passed or in this schedule")),
        ("R3", tr("تعارض المواعيد", "Time conflicts"), "",
         tr("لا يوجد أي تداخل", "No lectures overlap")),
        ("R4", tr("الساعات المعتمدة", "Credit hours"),
         tr(f"{ar_hours(hours)} تحتاج موافقة المرشد الأكاديمي قبل التسجيل",
            f"{hours} hours need your academic advisor's approval before you register")
         if hours > MAX_HOURS else "",
         tr(f"{ar_hours(hours)} ضمن الحد المسموح", f"{hours} hours is within your limit")),
        ("R5", tr("المقاعد", "Seats"),
         tr("عدد المقاعد غير منشور لبعض الشعب، فتأكد منه عند التسجيل",
            "Seats are not published for some sections. Check them when you register")
         if unknown else "",
         tr("في كل شعبة مقعد متاح", "Every section has a free seat")),
        ("R6", tr("الطرح هذا الفصل", "Offered this semester"), "",
         tr("كل الشعب من جدول هذا الفصل", "Every section is in this semester's timetable")),
        ("R7", tr("إعادة المواد", "Repeated courses"), "",
         tr("لا توجد إعادة غير مسموحة", "No course is repeated against the rules")),
        ("R8", tr("شعبة واحدة لكل مادة", "One section per course"), "",
         tr("لكل مادة شعبة واحدة", "Each course has one section")),
        ("R9", tr("المواد الصعبة", "Difficult courses"), "",
         tr(f"{hard} من {max_hard(record)} مسموح بها", f"{hard} of {max_hard(record)} allowed")),
    ]
    report = []
    for rule, title, pending, fine in lines:
        source = load if rule == "R4" else _hard_source(record) if rule == "R9" else cite(
            *SOURCES[rule])
        if rule in broken:
            errors = broken[rule]
            report.append(RuleCheck(rule=rule, title=title, status="failed",
                                    detail=listed(e.message for e in errors),
                                    source=errors[0].source))
        else:
            report.append(RuleCheck(rule=rule, title=title, detail=pending or fine,
                                    status="pending" if pending else "ok", source=source))
    return report

