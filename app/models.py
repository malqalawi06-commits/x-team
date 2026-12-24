"""Shared data shapes. All three parts of the system exchange these.

Changing a field here affects everyone, so tell the team first.
"""
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Shape(BaseModel):
    # Unknown fields are errors, so typos fail loudly.
    model_config = ConfigDict(extra="forbid")


# --- Uploaded by the admin ---

class Course(Shape):
    code: str
    name: str
    credits: int = Field(ge=0)
    prerequisites: list[str] = []
    corequisites: list[str] = []
    min_completed_hours: int = 0  # "90CH" in the prerequisites column means 90
    difficulty: int = Field(ge=1, le=5)
    year: int | None = None  # the year the degree plan puts it in, if the catalog says


class Day(str, Enum):
    SUN = "sun"
    MON = "mon"
    TUE = "tue"
    WED = "wed"
    THU = "thu"
    FRI = "fri"
    SAT = "sat"


class Meeting(Shape):
    day: Day
    start: int = Field(ge=0, lt=1440)  # minutes after midnight: 08:30 is 510
    end: int = Field(gt=0, le=1440)


class Section(Shape):
    course_code: str
    section_id: str
    name: str  # kept here because many timetable courses are not in the catalog
    credits: int = Field(ge=0)
    meetings: list[Meeting] = []  # empty = no set time (training, project): keep it
    room: str | None = None
    seats: int | None = None  # 0 = full, None = unknown


# --- Read from the study plan ---

class CourseStatus(str, Enum):
    COMPLETED = "completed"      # has a final grade, including F
    IN_PROGRESS = "in_progress"  # counts in neither the GPA nor the hours
    EXEMPT = "exempt"            # معفى or ناجح: passed, but not in the GPA
    UNCLEAR = "unclear"          # needs a question


class TakenCourse(Shape):
    code: str
    name: str = ""
    credits: int = Field(ge=0)
    grade: str | None = None  # None = unreadable or in progress, never a guess
    status: CourseStatus
    term: str | None = None  # tells repeats apart
    outside_catalog: bool = False  # the student said to keep it although no code matches


class Question(Shape):
    """Something unclear in the plan that the student must answer."""
    id: str
    text: str
    text_en: str = ""
    options: list[str] = []
    answer: str | None = None


class Requirement(Shape):
    """A group in the plan, such as elective university requirements.

    It comes from the student's plan: the catalog does not separate electives.
    """
    name: str
    required_hours: int
    printed_hours: int  # in report-sample this also counts courses in progress
    course_codes: list[str]


class StudentRecord(Shape):
    """Holds no name or university number: those stay in the users table."""
    courses: list[TakenCourse]
    questions: list[Question] = []
    printed_gpa: float | None = None
    printed_hours: int | None = None
    gpa: float | None = None  # what we calculate
    completed_hours: int = 0  # what we calculate
    on_probation: bool = False
    requirements: list[Requirement] = []  # empty if the plan does not list them
    major: str = ""  # as printed, so the student need not type it for the advisor
    confirmed: bool = False  # nothing may use the record until this is True


# --- Read from the student's message by the AI ---
# No defaults here: Groq strict mode needs every field to be required.

class Wishes(Shape):
    target_hours: int | None
    earliest_start: str | None  # "09:00" for "no 8 o'clock lectures"
    latest_end: str | None      # "HH:MM"
    free_days: list[Day]
    wanted_courses: list[str]   # as the student wrote them; match to the catalog later
    avoided_courses: list[str]
    avoid_difficult: bool       # no course with difficulty 4 or 5


class ScheduleRequest(Shape):
    conditions: Wishes      # never broken
    preferences: Wishes     # may be broken, with a reason
    raise_gpa: bool         # wants a schedule that lifts the GPA
    not_understood: list[str]

    @model_validator(mode="before")
    @classmethod
    def _older(cls, data):
        """Requests saved before raise_gpa existed can still be opened."""
        return {"raise_gpa": False, **data} if isinstance(data, dict) else data


class Recommended(Shape):
    """The schedule we would pick, which may differ from the request."""
    sections: list[tuple[str, str]]  # (course code, section id)
    reasons: list[str]  # keys of rules/recommend.py REASONS, each checked to be true


class Planning(Shape):
    """What the student has decided after confirming the record."""
    text: str = ""
    request: ScheduleRequest | None = None
    ready: bool = False  # the student checked how the request was understood
    recommended: Recommended | None = None  # kept, so it never changes on its own
    chosen: list[tuple[str, str]] = []  # (course code, section id)
    finalized: bool = False  # confirmed for planning. Nothing is ever registered.


# --- Results shown to the student ---

class Source(Shape):
    article: int
    quote: str  # word for word from the guide
    page: int | None = None


class Violation(Shape):
    rule: str  # "R1" to "R9"
    message: str
    course_codes: list[str] = []
    source: Source | None = None


class Eligibility(Shape):
    course_code: str
    allowed: bool
    kind: str = "eligible"  # why, in one word. Groups the courses on the page.
    conditional: bool = False  # allowed only if an in-progress prerequisite is passed
    offered_as: list[str] = []  # same name in the timetable under other codes
    reason: str
    together: list[str] = []  # corequisites to take in the same schedule
    waiting_on: list[str] = []  # in-progress courses that must be passed first
    source: Source | None = None  # None = the reason comes from the plan, not the guide


class Schedule(Shape):
    sections: list[Section]
    total_hours: int
    reasons: list[str] = []
    met_conditions: list[str] = []
    met_preferences: list[str] = []
    unmet_preferences: list[str] = []  # each one says why
    conditional_on: list[str] = []
    difficult_courses: int = 0
    sources: list[Source] = []
    needs_advisor_approval: bool = False


class ScheduleResult(Shape):
    schedules: list[Schedule] = Field(max_length=3)
    message: str | None = None  # such as why only 13 of 15 hours are possible
    suggestions: list[str] = []  # which single condition to drop when nothing fits


class RuleCheck(Shape):
    """One line of the final review."""
    rule: str
    title: str
    status: str  # "ok", "pending" (still depends on something) or "failed"
    detail: str
    source: Source | None = None
