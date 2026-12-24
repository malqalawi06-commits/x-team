"""End-to-end rules checks using the supplied plans, independent of OCR."""
import csv
from pathlib import Path

import pytest

from app.models import (
    Course, Meeting, ScheduleRequest, Section, StudentRecord, TakenCourse, Wishes,
)
from app.rules.checker import check_eligibility, check_schedule
from app.rules.scheduler import build_schedules
from app.rules.totals import calculate_totals


DATA = Path(__file__).resolve().parents[1] / "data"

# Only course codes and grades in chronological order, grouped by semester.
PLANS = {
    "s1001": {
        "2024-1": "1910011100:B 1910011101:A- 121601101:B+ 121602101:B 110101152:B- 110108101:C",
        "2024-2": "1910011110:B 1910011111:A 1910011123:C+ 110101102:F 110108103:B",
        "2025-1": "1714041118:A 110101102:C 1910011250:C+ 151003260:B+ 1701081136:W",
        "2026-1": "1714041117:A- 1910011240:C 1910011351:B- 1910011460:B",
    },
    "s1002": {
        "2023-1": "1910011100:A 1910011101:A 121601101:A- 121602101:B+ 110101152:A- 110108101:B+",
        "2023-2": "1910011110:A- 1910011111:A 1910011123:B+ 110101102:B 110108103:A-",
        "2024-1": "1910011250:A- 1910011212:B+ 1910011213:A 151003260:A- 1714041118:A",
        "2024-2": "151002240:A- 151002241:A 1910011240:B 110101241:B+ 110408240:B",
        "2025-1": "1910011351:B 1910011460:A- 1910011320:B+ 1714041117:A",
        "2026-1": "110408343:B 110101408:B- 1910011431:B+ 1910011423:B",
    },
    "s1003": {
        "2024-2": "1910011100:C 1910011101:B- 121601101:C 121602101:C- 110101152:D+",
        "2025-1": "1910011110:D 1910011111:C+ 110108101:F 1714041118:B",
        "2025-2": "1910011123:D+ 110108103:F 1714041117:B-",
        "2026-1": "1910011250:F 151003260:C-",
    },
}


def rows(filename):
    with (DATA / filename).open(encoding="utf-8-sig", newline="") as file:
        yield from csv.DictReader(file)


@pytest.fixture
def catalog():
    courses = []
    for row in rows("catalog.csv"):
        prerequisite = row["prerequisites"]
        minimum = int(prerequisite[:-2]) if prerequisite.endswith("CH") else 0
        courses.append(Course(
            code=row["code"], name=row["name"], credits=int(row["credits"]),
            difficulty=int(row["difficulty"]), min_completed_hours=minimum,
            prerequisites=[] if minimum else prerequisite.split(),
            corequisites=row["corequisites"].split(),
        ))
    return courses


def minutes(value):
    hours, minute = map(int, value.split(":"))
    return hours * 60 + minute


@pytest.fixture
def timetable():
    return [
        Section(
            course_code=row["code"], section_id=row["section"], name=row["name"],
            credits=int(row["credits"]), room=row["room"] or None,
            meetings=[
                Meeting(day=day.lower(), start=minutes(row["start"]), end=minutes(row["end"]))
                for day in row["days"].split("|") if day
            ],
        )
        for row in rows("timetable_2026-2.csv")
    ]


def plan(sample, catalog):
    credits = {course.code: course.credits for course in catalog}
    courses = []
    for term, attempts in PLANS[sample].items():
        for attempt in attempts.split():
            code, grade = attempt.split(":")
            courses.append(TakenCourse(
                code=code, credits=credits[code], grade=grade, status="completed", term=term,
            ))
    return calculate_totals(StudentRecord(courses=courses, confirmed=True))


@pytest.mark.parametrize("sample,gpa,hours,probation", [
    ("s1001", 2.85, 50, False),
    ("s1002", 3.40, 79, False),
    ("s1003", 1.45, 29, True),
])
def test_plan_totals(sample, gpa, hours, probation, catalog):
    record = plan(sample, catalog)
    assert (record.gpa, record.completed_hours, record.on_probation) == (gpa, hours, probation)


def test_failed_data_structures_blocks_database_and_lab(catalog, timetable):
    record = plan("s1003", catalog)
    entries = {e.course_code: e for e in check_eligibility(record, catalog, timetable)}
    for code in ("151002240", "151002241"):
        assert not entries[code].allowed
        assert entries[code].reason and entries[code].source.quote


@pytest.mark.parametrize("sample,target,expected", [("s1002", 18, 16), ("s1003", 24, 12)])
def test_best_feasible_load(sample, target, expected, catalog, timetable):
    record = plan(sample, catalog)
    empty = Wishes(target_hours=None, earliest_start=None, latest_end=None,
                   free_days=[], wanted_courses=[], avoided_courses=[],
                   avoid_difficult=False)
    request = ScheduleRequest(
        conditions=empty, preferences=empty.model_copy(update={"target_hours": target}),
        not_understood=[],
    )
    result = build_schedules(request, record, catalog, timetable)
    assert result.schedules and result.schedules[0].total_hours == expected
    assert result.message or result.schedules[0].unmet_preferences
    hard = {c.code for c in catalog if c.difficulty >= 4}
    for schedule in result.schedules:
        assert not check_schedule(schedule.sections, record, catalog, timetable)
        assert schedule.total_hours == sum(s.credits for s in schedule.sections) <= expected
        if record.on_probation:
            assert schedule.total_hours == 12
            assert sum(s.course_code in hard for s in schedule.sections) <= 1


def test_report_sample():
    from app.models import Requirement

    catalog = [Course(code=row["code"], name=row["name"], credits=row["credits"],
                      difficulty=row["difficulty"], prerequisites=row["prerequisites"].split())
               for row in rows("report-sample/catalog.csv")]
    timetable = [Section(course_code=row["code"], name=row["name"], credits=row["credits"],
                         section_id=row["section"], seats=row["seats"] or None,
                         meetings=[Meeting(day=d.lower(), start=minutes(row["start"]),
                                           end=minutes(row["end"]))
                                   for d in row["days"].split("|") if d])
                 for row in rows("report-sample/timetable.csv")]
    # Grades in plan-report.pdf by course suffix, excluding duplicate equivalence rows.
    attempts = {
        "77010111": "B+ A B A- IP C+",
        "77020212": "A B- A+",
        "77030310": "B C+ B+ A C B C+ A-",
        "77040411": "B A- C+ B+ A C B- C+ B D+ B A B+ C- D B IP IP IP IP - - - - B A+ C+ B- A- B+",
        "77050512": "A- B+ IP",
    }
    credits = {c.code: c.credits for c in catalog}
    courses = []
    for prefix, grades in attempts.items():
        for i, grade in enumerate(grades.split(), 1):
            code = f"{prefix}{i:02d}"
            if grade != "-":
                courses.append(TakenCourse(code=code, credits=credits[code],
                                           grade=None if grade == "IP" else grade,
                                           status="in_progress" if grade == "IP" else "completed"))
    courses.extend(TakenCourse(code=k, credits=3, status="exempt")
                   for k in ["7706061098", "7706061099"])
    group = Requirement(name="اختياري الجامعة", required_hours=9, printed_hours=9,
                        course_codes=[k for k in credits if k.startswith("770202")])
    record = calculate_totals(StudentRecord(courses=courses, printed_gpa=2.83,
                                            requirements=[group], confirmed=True))
    assert (record.gpa, record.completed_hours) == (2.89, 110)
    assert record.questions and "2.83" in record.questions[0].text
    entries = {e.course_code: e for e in check_eligibility(record, catalog, timetable)}
    project = entries["7704041121"]
    assert not project.allowed and project.offered_as == ["7708880499"]
    assert "3" in project.reason and "1" in project.reason
    assert entries["7705051205"].allowed
    for code in ["7705051206", "7702021205", "7702021209"]:
        assert not entries[code].allowed

    empty = Wishes(target_hours=None, earliest_start=None, latest_end=None,
                   free_days=[], wanted_courses=[], avoided_courses=[],
                   avoid_difficult=False)
    request = ScheduleRequest(conditions=empty, preferences=empty, not_understood=[])
    result = build_schedules(request, record, catalog, timetable)
    assert result.schedules
    for schedule in result.schedules:
        assert not check_schedule(schedule.sections, record, catalog, timetable)
        assert not set(group.course_codes).intersection(s.course_code for s in schedule.sections)
