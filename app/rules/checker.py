from ..models import Course, Eligibility, Section, StudentRecord, Violation


def check_schedule(
    sections: list[Section],
    record: StudentRecord,
    catalog: list[Course],
    timetable: list[Section],
    advisor_approved: bool = False,
) -> list[Violation]:
    """Return every broken rule (R1 to R9), not only the first. Empty = valid."""
    raise NotImplementedError("check_schedule")


def check_eligibility(
    record: StudentRecord, catalog: list[Course], timetable: list[Section]
) -> list[Eligibility]:
    """Journey 3: every course, allowed or not, with a reason and a source."""
    raise NotImplementedError("check_eligibility")
