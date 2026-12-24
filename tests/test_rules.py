import pytest

from app.models import (Course, Meeting, Requirement, ScheduleRequest, Section,
                        StudentRecord, TakenCourse, Wishes)
from app.rules.checker import check_eligibility, check_schedule
from app.rules.scheduler import build_schedules
from app.rules.totals import calculate_totals


def sample(n=4):
    catalog = [Course(code=str(i), name=f"Course {i}", credits=3, difficulty=2)
               for i in range(n)]
    timetable = [Section(course_code=c.code, section_id="1", name=c.name, credits=3)
                 for c in catalog]
    return StudentRecord(courses=[], confirmed=True), catalog, timetable


def taken(code, grade, term=None, status="completed"):
    return TakenCourse(code=code, grade=grade, credits=3, term=term, status=status)


def meeting(start):
    return Meeting(day="sun", start=start, end=start+60)


@pytest.mark.parametrize("rule", [f"R{i}" for i in range(1, 10)])
def test_individual_rules(rule):
    record, catalog, timetable = sample(7)
    sections = timetable[:4]
    if rule == "R1":
        catalog[0].min_completed_hours = 80
        record.completed_hours = 79
    elif rule == "R2":
        catalog[0].corequisites = ["5"]
    elif rule == "R3":
        sections[0].meetings = [meeting(510)]
        sections[1].meetings = [meeting(569)]
    elif rule == "R4":
        sections.pop()
    elif rule == "R5":
        sections[0].seats = 0
    elif rule == "R6":
        sections[0] = sections[0].model_copy(update={"section_id": "fake"})
    elif rule == "R7":
        record.courses = [taken("0", "C+")]
    elif rule == "R8":
        second_section = timetable[0].model_copy(update={"section_id": "2"})
        timetable.append(second_section)
        sections[-1] = second_section
    elif rule == "R9":
        for course in catalog[:3]:
            course.difficulty = 4
    violations = check_schedule(sections, record, catalog, timetable)
    assert [v.rule for v in violations] == [rule]
    assert violations[0].source.quote and violations[0].message


def test_all_errors_and_approval():
    r, c, t = sample(7)
    r.gpa = 3
    assert not check_schedule(t, r, c, t, advisor_approved=True)
    r.gpa = 2.99
    assert check_schedule(t, r, c, t, advisor_approved=True)
    c[0].prerequisites = ["X"]
    c[0].corequisites = ["Y"]
    t[0].seats = 0
    assert {v.rule for v in check_schedule([t[0], t[0]], r, c, t)} == {"R1", "R2", "R4", "R5", "R8"}


def test_touching_timeless_and_conditional():
    r, c, t = sample()
    t[0].meetings = [meeting(510)]
    t[1].meetings = [meeting(570)]
    c[0].prerequisites = ["X"]
    r.courses = [taken("X", None, status="in_progress"), taken("1", "C-")]
    assert check_eligibility(r, c, t)[0].conditional
    assert not check_schedule(t, r, c, t)


def test_repeats_exemptions_and_withdrawals():
    r, _, _ = sample()
    r.courses = [taken("x", "D", "2025-2"), taken("x", "F", "2025-1"),
                 taken("x", "W", "2026-1"), taken("y", "I"), taken("z", "P"),
                 taken("u", None, status="exempt"), taken("v", "F")]
    calculate_totals(r)
    assert (r.gpa, r.completed_hours, r.on_probation) == (0.75, 9, True)


def wishes(**kwargs):
    return Wishes(target_hours=None, earliest_start=None, latest_end=None, free_days=[],
                  wanted_courses=[], avoided_courses=[]).model_copy(update=kwargs)


def test_deterministic_conditions_and_preferences():
    r, c, t = sample(6)
    t[0].meetings = [meeting(510)]
    t[1].meetings = [meeting(600)]
    request = ScheduleRequest(conditions=wishes(earliest_start="09:00", wanted_courses=["Course 1"]),
                              preferences=wishes(free_days=["sun"], target_hours=12),
                              not_understood=[])
    result = build_schedules(request, r, c, t)
    assert result == build_schedules(request, r, c[::-1], t[::-1])
    assert len(result.schedules) == 3
    for s in result.schedules:
        assert t[0] not in s.sections and t[1] in s.sections
        assert s.unmet_preferences and not check_schedule(s.sections, r, c, t)
    request.conditions.avoided_courses = ["1"]
    assert not build_schedules(request, r, c, t).schedules


def test_partial_load_and_absolute_limit():
    r, c, t = sample(5)
    c[-1].credits = t[-1].credits = 1
    request = ScheduleRequest(conditions=wishes(target_hours=15), preferences=wishes(),
                              not_understood=[])
    result = build_schedules(request, r, c, t)
    assert result.schedules[0].total_hours == 13
    assert "13" in result.message and "15" in result.message
    r, c, t = sample(8)
    r.gpa = 4
    assert [e.rule for e in check_schedule(t, r, c, t, True)] == ["R4"]


def test_graduation_exception_needs_evidence():
    r, c, t = sample(2)
    r.completed_hours = 126
    assert check_schedule(t, r, c, t)[0].rule == "R4"
    r.requirements = [Requirement(name="remaining", required_hours=6,
                                  printed_hours=0, course_codes=["0", "1"])]
    assert not check_schedule(t, r, c, t)

    request = ScheduleRequest(conditions=wishes(target_hours=6), preferences=wishes(),
                              not_understood=[])
    assert not build_schedules(request, r, c, t).schedules


def test_website_shows_basic_load_rules_only():
    record, catalog, timetable = sample(7)
    record.gpa = 3.5
    request = ScheduleRequest(conditions=wishes(target_hours=21), preferences=wishes(),
                              not_understood=[])
    result = build_schedules(request, record, catalog, timetable)
    assert result.schedules[0].total_hours == 18
    assert "الحد الأعلى المسموح هو 18 ساعة" in result.message
    quotes = {source.article: source.quote for source in result.schedules[0].sources}
    assert "12 ساعة" in quotes[3]
    assert "18 ساعة" in quotes[4]
    assert "تخرج" not in quotes[3]
    assert "موافقة" not in quotes[4]


@pytest.mark.parametrize("printed_hours", [0, 6])
def test_printed_hours_discrepancy(printed_hours):
    record = StudentRecord(courses=[taken("x", "B")], printed_hours=printed_hours)
    calculate_totals(record)
    assert record.completed_hours == 3
    assert record.printed_hours == printed_hours
    assert [q.id for q in record.questions] == ["rules-hours"]
    question = record.questions[0]
    assert f"المطبوعة {printed_hours}" in question.text
    assert "المحسوبة 3" in question.text

    question.answer = "تم التحقق"
    calculate_totals(record)
    assert record.questions == [question]
    assert record.questions[0].answer == "تم التحقق"

    record.courses.append(taken("y", "B"))
    calculate_totals(record)
    if printed_hours == 6:
        assert record.questions == []
    else:
        assert record.questions[0].answer is None
        assert "المحسوبة 6" in record.questions[0].text


@pytest.mark.parametrize("printed_hours", [None, 3, 6])
def test_printed_gpa_and_hours_are_reviewed_independently(printed_hours):
    record = StudentRecord(
        courses=[taken("x", "B")], printed_gpa=2.5, printed_hours=printed_hours,
    )
    calculate_totals(record)
    assert [q.id for q in record.questions] == (
        ["rules-gpa", "rules-hours"] if printed_hours == 6 else ["rules-gpa"]
    )


@pytest.mark.parametrize("grade,allowed", [("C-", True), ("C", True), ("C+", False)])
def test_repeat_threshold_for_eligibility_and_schedule(grade, allowed):
    record, catalog, timetable = sample()
    record.courses = [taken("0", grade)]
    entry = check_eligibility(record, catalog, timetable)[0]
    assert entry.allowed is allowed
    violations = check_schedule(timetable, record, catalog, timetable)
    assert [v.rule for v in violations] == ([] if allowed else ["R7"])
    if not allowed:
        assert entry.source.article == 12
        assert "أعلى من C" in entry.source.quote


def test_hashemite_scale_uses_best_attempt_and_counts_credits_once():
    record = StudentRecord(courses=[
        taken("x", "C", "2025-1"),
        taken("x", "F", "2025-2"),
        taken("y", "أ", "2025-2"),
        taken("z", "A+", "2025-2"),
        taken("w", "+د", "2025-2"),
    ])
    calculate_totals(record)
    assert record.gpa == 2.94  # (2.25 + 3.75 + 4.00 + 1.75) / 4
    assert record.completed_hours == 12
    assert not record.on_probation
