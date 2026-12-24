from ..models import Course, ScheduleRequest, ScheduleResult, Section, StudentRecord


def build_schedules(
    request: ScheduleRequest,
    record: StudentRecord,
    catalog: list[Course],
    timetable: list[Section],
) -> ScheduleResult:
    """Journey 4: up to 3 schedules, each passing check_schedule.

    The same input must give the same output: sort, and use no randomness.
    """
    raise NotImplementedError("build_schedules")
