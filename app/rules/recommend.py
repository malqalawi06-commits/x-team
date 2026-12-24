"""The recommended schedule: what we would pick for this student, request or not.

These functions build a few valid schedules and the facts about each. ai/choose.py picks
one of them. If it cannot, `best` does. Either way every rule is already kept, and only
reasons that are true of the schedule can be shown.
"""
from ..i18n import tr
from ..models import Course, Recommended, Schedule, ScheduleRequest, Section, StudentRecord
from .checker import (HARD, MAX_HOURS, MIN_HOURS, PROBATION_HOURS, graduating_hours, history,
                      probation)
from .scheduler import _Search, _with_codes

YEAR_HOURS = 33  # a 132-hour plan over four years
STRONG, WEAK = 3.0, 2.5  # the guide's "very good", and below its "good"
MAX_CANDIDATES = 6

REASONS = {
    "on_plan": lambda f: tr(f"{f['on_plan']} من موادها مكانها في خطة التخصص سنتك الحالية أو قبلها",
                            f"{f['on_plan']} of its courses belong to your current year or earlier "
                            "in the degree plan"),
    "unlocks": lambda f: tr(f"تفتح لك {f['unlocks']} من المواد اللاحقة",
                            f"It opens {f['unlocks']} later courses for you"),
    "repeats": lambda f: tr("تعيد مادة علامتك فيها منخفضة، والعلامة الأخيرة هي التي تُحتسب",
                            "You repeat a course with a low grade, and the last grade counts"),
    "light": lambda f: tr("بلا مواد صعبة، وهذا أنسب لمعدلك أو لهدفك برفعه",
                          "No difficult courses, which suits your GPA or your aim to raise it"),
    "challenge": lambda f: tr("معدلك جيد، فيمكنك أخذ مادة صعبة مبكرًا",
                              "Your GPA is strong enough to take a difficult course early"),
    "load": lambda f: tr(f"عدد الساعات ({f['hours']}) مناسب لمعدلك",
                         f"The load ({f['hours']} hours) suits your GPA"),
    "request": lambda f: tr("تحقق كل ما طلبته", "It meets everything you asked for"),
}


def student_year(record: StudentRecord) -> int:
    return min(4, record.completed_hours // YEAR_HOURS + 1)


def careful(request: ScheduleRequest, record: StudentRecord) -> bool:
    return request.raise_gpa or (record.gpa is not None and record.gpa < WEAK)


def ideal_hours(request, record) -> int:
    if probation(record):
        return PROBATION_HOURS
    if careful(request, record):
        return 13 if request.raise_gpa else 15
    return 17 if (record.gpa or 0) >= STRONG else 15


def candidates(request: ScheduleRequest, record: StudentRecord, catalog: list[Course],
               timetable: list[Section]) -> list[tuple[Schedule, dict]]:
    """A few different valid schedules, each with its facts, best first."""
    hard, _ = _with_codes(request.conditions, catalog)
    soft, _ = _with_codes(request.preferences, catalog)
    wishes = _merge(hard, soft)
    asked = wishes.target_hours
    ideal, easy = ideal_hours(request, record), careful(request, record)
    year, courses = student_year(record), {c.code: c for c in catalog}
    passed, _, grades = history(record)

    def rank(code):
        """Courses this student should take first."""
        course, later = courses[code], sum(code in c.prerequisites for c in catalog)
        if code in passed:
            return (0 if request.raise_gpa else 9), course.difficulty, 0
        return max(course.year or year, year) - year, course.difficulty if easy else 0, -later

    # The request becomes a preference here, except that no rule is ever relaxed.
    free = hard.model_copy(update=dict(
        target_hours=None, earliest_start=None, latest_end=None, free_days=[],
        wanted_courses=[], avoided_courses=[], avoid_difficult=False))
    aim = wishes.model_copy(update={"avoid_difficult": wishes.avoid_difficult or easy})
    top = PROBATION_HOURS if probation(record) else MAX_HOURS
    loads = [h for h in dict.fromkeys([ideal, asked or ideal, ideal + 1, ideal - 1])
             if MIN_HOURS <= h <= top]
    if final := graduating_hours(record):
        loads = [final] if final <= top else loads

    found: dict[tuple, tuple[Schedule, dict]] = {}

    def add(load):
        search = _Search(free, aim, record, catalog, timetable, rank)
        for sections in search.schedules(load)[:2]:
            # Described against what was asked, not against our own aim for easy courses.
            search.soft = wishes
            schedule = search.present(sections, load)
            search.soft = aim
            found.setdefault(tuple((s.course_code, s.section_id) for s in sections),
                             (schedule, _facts(schedule, record, catalog, year, passed, grades,
                                               easy, ideal)))

    for load in loads:
        add(load)
    if not found:  # few courses are open: the largest load that works
        for load in range(top, MIN_HOURS - 1, -1):
            add(load)
            if found:
                break
    return sorted(found.values(), key=lambda item: -item[1]["score"])[:MAX_CANDIDATES]


def _merge(hard, soft):
    """Conditions and preferences together. A condition wins where both say something."""
    both = lambda field: list(dict.fromkeys([*getattr(hard, field), *getattr(soft, field)]))
    return hard.model_copy(update=dict(
        target_hours=hard.target_hours or soft.target_hours,
        earliest_start=hard.earliest_start or soft.earliest_start,
        latest_end=hard.latest_end or soft.latest_end,
        free_days=both("free_days"), wanted_courses=both("wanted_courses"),
        avoided_courses=both("avoided_courses"),
        avoid_difficult=hard.avoid_difficult or soft.avoid_difficult))


def _facts(schedule, record, catalog, year, passed, grades, easy, ideal) -> dict:
    courses = {c.code: c for c in catalog}
    codes = [s.course_code for s in schedule.sections]
    new = [c for c in codes if c not in passed]
    facts = {
        "hours": schedule.total_hours,
        "difficult": schedule.difficult_courses,
        "on_plan": sum((courses[c].year or 9) <= year for c in new),
        "unlocks": sum(any(p in new for p in c.prerequisites) for c in catalog
                       if c.code not in passed and c.code not in codes),
        "repeats": sum(c in passed for c in codes),
        "missed": len(schedule.unmet_preferences),
    }
    difficulty = sum(courses[c].difficulty * courses[c].credits for c in codes)
    facts["score"] = (
        2 * facts["on_plan"] + facts["unlocks"] - 2 * abs(facts["hours"] - ideal)
        - 2 * facts["missed"] + (4 * facts["repeats"] - difficulty / 3 if easy else 0)
        - (6 if easy else 0) * facts["difficult"])
    strong = (record.gpa or 0) >= STRONG
    facts["true"] = [key for key, holds in {
        "on_plan": facts["on_plan"], "unlocks": facts["unlocks"], "repeats": facts["repeats"],
        "light": easy and not facts["difficult"],
        "challenge": strong and not easy and facts["difficult"],
        "load": record.gpa is not None and abs(facts["hours"] - ideal) <= 1,
        "request": schedule.met_preferences and not schedule.unmet_preferences,
    }.items() if holds]
    return facts


def best(options: list[tuple[Schedule, dict]]) -> Recommended:
    """The choice without AI: the highest score."""
    return pick(options, 0, [])


def pick(options, index: int, reasons: list[str]) -> Recommended:
    schedule, facts = options[index]
    kept = [r for r in dict.fromkeys(reasons) if r in facts["true"]] or facts["true"]
    return Recommended(sections=[(s.course_code, s.section_id) for s in schedule.sections],
                       reasons=kept[:3])
