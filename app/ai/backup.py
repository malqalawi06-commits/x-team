"""Reads a schedule request without AI, for when Groq cannot be reached.

It knows fewer ways to say things. Whatever it does not recognise is given back to
the student, who checks the result in any case.
"""
import re

from ..i18n import DAYS
from ..models import Course, Day, ScheduleRequest, Wishes
from .privacy import normalise

_OPTIONAL = re.compile("اذا بتقدر|اذا امكن|اذا في مجال|لو في مجال|يا ريت|يفضل|بفضل|افضل|"
                       r"if possible|if you can|prefer|ideally|would like")
# Spelled as normalise() leaves them. ثلاثاء and اربعاء are days, not hours, and differ.
_HOURS = {"ثمانيه": 8, "تسعه": 9, "عشره": 10, "احدعش": 11, "ثنتين": 2, "ثلاثه": 3,
          "اربعه": 4, "خمسه": 5}
_TIME = r"(?:الساعه\s*|ال)?(\d{1,2})(?::(\d\d))?\s*(am|pm|صباحا|مساء)?"


def _blank() -> Wishes:
    return Wishes(target_hours=None, earliest_start=None, latest_end=None, free_days=[],
                  wanted_courses=[], avoided_courses=[], avoid_difficult=False)


def _clock(found) -> str:
    hour = int(found[1])
    if found[3] in ("pm", "مساء") and hour < 12 or not found[3] and 1 <= hour <= 7:
        hour += 12  # lectures run from 08:00 to 21:00
    return f"{hour:02}:{found[2] or '00'}"


def parse_request(text: str, catalog: list[Course]) -> ScheduleRequest:
    hard, soft, unknown, raise_gpa = _blank(), _blank(), [], False
    text = normalise(text).lower()
    for word, hour in _HOURS.items():  # "قبل التسعه" is as common as "قبل الساعه 9"
        text = re.sub(rf"\bال{word}\b", str(hour), text)
    # "Thursday free, if possible": the mark belongs to the wish before the comma.
    text = re.sub(rf"[,،]\s*(?={_OPTIONAL.pattern})", " ", text)
    pieces = re.split(r"[,،;\n]|\.(?!\d)|\band\b|\bbut\b|\bبس\b| و(?=ما |بد|ال|يفضل|بفضل)", text)
    for part in filter(None, (p.strip() for p in pieces)):
        wishes = soft if _OPTIONAL.search(part) else hard
        found = False
        if hours := re.search(r"\b(\d+)\s*(?:ساع|credit|hours?\b|hrs?\b)", part):
            wishes.target_hours, found = int(hours[1]), True
        elif time := (re.search(rf"(?:قبل|before|by|until|till)\s*{_TIME}", part)
                      if re.search("finish|end|done|leave|اخلص|انهي|انتهي|اروح|يخلص", part)
                      else None):
            wishes.latest_end, found = _clock(time), True
        elif time := re.search(rf"(?:قبل|before|earlier than)\s*{_TIME}", part):
            wishes.earliest_start, found = _clock(time), True
        elif time := re.search(rf"(?:بعد|after|from|من)\s*{_TIME}", part):
            wishes.earliest_start, found = _clock(time), True
        elif re.search(r"(?:الساعه|at|no|avoid|بدون)\s*0?8\b|\b8\s*(?:am|o'clock)", part):
            wishes.earliest_start, found = "09:00", True
        if re.search("صعب|difficult|hard course|hard class|heavy", part):
            wishes.avoid_difficult = found = True
        for day, (arabic, english) in DAYS.items():
            if normalise(arabic) in part or re.search(rf"\b{english[:3].lower()}\w*\b", part):
                if re.search("فاض|عطله|بدون|فارغ|free|off\\b|avoid|\\bno\\b|without", part):
                    wishes.free_days.append(Day(day))
                    found = True
        for course in catalog:
            if course.code.lower() in part or normalise(course.name).lower() in part:
                avoid = re.search("بدون|ما بدي|avoid|without", part)
                (wishes.avoided_courses if avoid else wishes.wanted_courses).append(course.code)
                found = True
        if re.search("(ارفع|رفع|احسن|تحسين).*معدل|(raise|improve|increase).*gpa", part):
            raise_gpa = found = True
        if not found:
            unknown.append(part)
    return ScheduleRequest(conditions=hard, preferences=soft, raise_gpa=raise_gpa,
                           not_understood=unknown)
