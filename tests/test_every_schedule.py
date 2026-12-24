"""Many requests on the real files, checked by rules written again here from the brief."""
import itertools
import time
from pathlib import Path

import pytest

from app.files.reader import read_upload
from app.files.tables import read_catalog, read_timetable
from app.models import Day, ScheduleRequest, Wishes
from app.rules.scheduler import build_schedules
from app.rules.totals import calculate_totals

DATA = Path(__file__).resolve().parents[1] / "data"
EMPTY = dict(target_hours=None, earliest_start=None, latest_end=None, free_days=[],
             wanted_courses=[], avoided_courses=[], avoid_difficult=False)
CASES = {
    "s1001": ("catalog.csv", "timetable_2026-2.csv", "plans/s1001-plan.pdf"),
    "s1002": ("catalog.csv", "timetable_2026-2.csv", "plans/s1002-plan.pdf"),
    "s1003": ("catalog.csv", "timetable_2026-2.csv", "plans/s1003-plan.png"),
    "report": ("report-sample/catalog.csv", "report-sample/timetable.csv",
               "report-sample/plan-report.pdf"),
}
PASSING = "A+ A A- B+ B B- C+ C C- D+ D P".split()


@pytest.fixture(scope="module", params=CASES)
def case(request):
    catalog_file, timetable_file, plan = CASES[request.param]
    if plan.endswith("png"):
        pytest.importorskip("winrt.windows.media.ocr")
    catalog = read_catalog((DATA / catalog_file).read_bytes())
    timetable = read_timetable((DATA / timetable_file).read_bytes(), catalog)
    record = calculate_totals(read_upload((DATA / plan).read_bytes(), plan, catalog))
    return record, catalog, timetable


def breaks(schedule, record, catalog, timetable, wishes):
    courses = {c.code: c for c in catalog}
    last = {}
    for row in sorted(record.courses, key=lambda r: r.term or ""):
        if row.status == "exempt" or row.grade in PASSING + ["F"]:
            last[row.code] = "P" if row.status == "exempt" else row.grade
    passed = {code for code, grade in last.items() if grade in PASSING}
    now = {r.code for r in record.courses if r.status == "in_progress"}
    codes = [s.course_code for s in schedule.sections]
    hours = sum(s.credits for s in schedule.sections)
    hard = sum(courses[c].difficulty >= 4 for c in codes)
    probation = record.gpa < 2
    top = 12 if probation else 21 if schedule.needs_advisor_approval and record.gpa >= 3 else 18
    for code in codes:
        yield "R1", not set(courses[code].prerequisites) <= passed | now
        yield "R1 unsaid", bool(set(courses[code].prerequisites) & now - passed
                                and not schedule.conditional_on)
        yield "R1 hours", record.completed_hours < courses[code].min_completed_hours
        yield "R2", not set(courses[code].corequisites) <= passed | now | set(codes)
        yield "R7", code in now or last.get(code) in PASSING[:8] + ["P"]
    minutes = [(m.day, minute) for s in schedule.sections for m in s.meetings
               for minute in range(m.start, m.end)]
    yield "R3", len(minutes) != len(set(minutes))
    yield "R4", not 12 <= hours <= top or hours != schedule.total_hours
    yield "R5", any(s.seats == 0 for s in schedule.sections)
    yield "R6", any(s not in timetable or courses[s.course_code].credits != s.credits
                    for s in schedule.sections)
    yield "R8", len(codes) != len(set(codes))
    yield "R9", hard > (1 if probation else 2) or hard != schedule.difficult_courses
    for group in record.requirements:
        if group.printed_hours >= group.required_hours and not now & set(group.course_codes):
            yield "group", bool(set(codes) & set(group.course_codes) - passed)
    clock = lambda t: int(t[:2]) * 60 + int(t[3:])
    for s in schedule.sections:
        for m in s.meetings:
            yield "free day", m.day in wishes.free_days
            yield "start", bool(wishes.earliest_start) and m.start < clock(wishes.earliest_start)
            yield "end", bool(wishes.latest_end) and m.end > clock(wishes.latest_end)
    yield "easy", wishes.avoid_difficult and hard > 0


def test_every_schedule_follows_every_rule_and_condition(case):
    record, catalog, timetable = case
    built = slowest = 0
    for hours, start, end, free, easy, as_condition in itertools.product(
            (None, 12, 15, 21, 24), (None, "09:00"), (None, "14:00"),
            ([], [Day.THU]), (False, True), (True, False)):
        wishes = Wishes(**EMPTY | dict(target_hours=hours, earliest_start=start, latest_end=end,
                                       free_days=free, avoid_difficult=easy))
        blank = Wishes(**EMPTY)
        request = ScheduleRequest(conditions=wishes if as_condition else blank,
                                  preferences=blank if as_condition else wishes,
                                  not_understood=[])
        began = time.perf_counter()
        result = build_schedules(request, record, catalog, timetable)
        slowest = max(slowest, time.perf_counter() - began)
        assert result.schedules or result.message
        timetables = {frozenset((s.course_code, m.day, m.start) for s in schedule.sections
                                for m in s.meetings) | {s.course_code for s in schedule.sections}
                      for schedule in result.schedules}
        assert len(timetables) == len(result.schedules), "two options look the same"
        for schedule in result.schedules:
            built += 1
            wrong = [rule for rule, bad in breaks(schedule, record, catalog, timetable,
                                                  request.conditions) if bad]
            assert not wrong, (wrong, request)
            for source in schedule.sources:
                guide = (DATA / "guide/registration-guide.md").read_text(encoding="utf-8")
                assert source.quote in guide
        if hours and result.schedules and result.schedules[0].total_hours != hours:
            assert result.message or result.schedules[0].unmet_preferences
    print(f"{built} schedules, slowest {slowest:.2f}s")
    assert built and slowest < 5
