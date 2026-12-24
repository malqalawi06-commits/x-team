"""Shared data shapes. All three parts of the system exchange these.

Changing a field here affects everyone, so tell the team first.
"""
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field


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


class Question(Shape):
    """Something unclear in the plan that the student must answer."""
    id: str
    text: str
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
    confirmed: bool = False  # nothing may use the record until this is True


# --- Read from the student's message by the AI ---
# These two have no defaults: Groq strict mode needs every field to be required.

class Wishes(Shape):
    target_hours: int | None
    earliest_start: str | None  # "09:00" for "no 8 o'clock lectures"
    latest_end: str | None      # "HH:MM"
    free_days: list[Day]
    wanted_courses: list[str]   # as the student wrote them; match to the catalog later
    avoided_courses: list[str]


class ScheduleRequest(Shape):
    conditions: Wishes      # never broken
    preferences: Wishes     # may be broken, with a reason
    not_understood: list[str]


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
    conditional: bool = False  # allowed only if an in-progress prerequisite is passed
    offered_as: list[str] = []  # same name in the timetable under other codes
    reason: str
    source: Source


class Schedule(Shape):
    sections: list[Section]
    total_hours: int
    reasons: list[str] = []
    unmet_preferences: list[str] = []  # each one says why
    sources: list[Source] = []
    needs_advisor_approval: bool = False


class ScheduleResult(Shape):
    schedules: list[Schedule] = Field(max_length=3)
    message: str | None = None  # such as why only 13 of 15 hours are possible
