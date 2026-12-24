"""Reads the university's own "خطة الطالب الدراسية" report. No network calls.

It has two courses on each line and may have several pages. Its text is stored in a
mixed-up order: numbers backwards, and the grades of two courses joined into one word.
So each character is placed by where it is printed on the page, as a reader sees it.
"""
import re
import unicodedata

from ..ai.privacy import normalise
from ..models import CourseStatus, Requirement, StudentRecord, TakenCourse
from .plan import GRADES, clean_grade

# Where each column is on a page 612 points wide: (from, to) for the middle of a character.
# The hours and the grade share one range, because their border differs between versions of
# the report. The hours are its digits and the grade is the rest.
_RIGHT = {"code": (553, 612), "name": (424, 553), "mark": (370.5, 424), "term": (330, 370.5)}
_LEFT = {"code": (273, 330), "name": (147, 273), "mark": (91.5, 147), "term": (40, 91.5)}
_TERMS = {"الاول": "1", "الثاني": "2", "الصيفي": "S"}


def read_report(data: bytes, catalog) -> StudentRecord | None:
    """None if this is not the university's report, so another reader can try."""
    import pymupdf

    if not data.startswith(b"%PDF") or not catalog:
        return None
    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass or len(document) > 12:
                return None
            lines = [line for page in document for line in _lines(page)]
    except (RuntimeError, ValueError):
        return None
    if not any("المتطلب:" in line.text(0, 612) for line in lines):
        return None
    record = _record(lines, {course.code: course for course in catalog})
    return record if record.courses else None


class _Line:
    """Everything printed at one height."""

    def __init__(self, y):
        self.y, self.chars, self.words = y, [], []

    def seen(self, column) -> str:
        """The characters in a column from right to left: the way Arabic is read."""
        return normalise("".join(
            c for x, c in sorted(self.chars, reverse=True) if column[0] <= x < column[1]))

    def number(self, column) -> str:
        """The digits in a column from left to right: the way numbers are read."""
        return "".join(c for c in self.seen(column) if c.isdigit())[::-1]

    def text(self, start, end) -> str:
        """The words that are wholly in this range."""
        words = [w for x0, x1, w in sorted(self.words, reverse=True) if start <= x0 and x1 <= end]
        return re.sub(r"[()]\s*(\w+)\s*[()]", r"(\1)", " ".join(words))


def _lines(page) -> list[_Line]:
    scale = 612 / page.rect.width
    chars = [(c["origin"][1] * scale, (c["bbox"][0] + c["bbox"][2]) / 2 * scale, c["c"])
             for block in page.get_text("rawdict")["blocks"] for line in block.get("lines", [])
             for span in line["spans"] for c in span["chars"] if c["c"].strip()]
    lines: list[_Line] = []
    for y, x, char in sorted(chars):
        if not lines or y - lines[-1].y > 3:
            lines.append(_Line(y))
        lines[-1].chars.append((x, char))
    for x0, _, x1, bottom, word, *_ in page.get_text("words"):
        line = min(lines, key=lambda line: abs(line.y + 1.5 - bottom * scale))
        line.words.append((x0 * scale, x1 * scale, unicodedata.normalize("NFKC", word)))
    return lines


def _record(lines, known) -> StudentRecord:
    record = StudentRecord(courses=[])
    group = None
    outside = False  # in the last table: courses taken outside the plan
    copies = {}  # index of a course in that table: the plan's code for the same course
    last = {}  # side of the page: (y, code, index of the course or None)
    for line in lines:
        whole = line.text(0, 612)
        if "التراكمي" in whole and record.printed_gpa is None:
            if found := re.search(r"\d[.,٫]\d+", line.seen((500, 562))[::-1]):
                record.printed_gpa = float(re.sub(r"[,٫]", ".", found[0]))
            if hours := line.number((420, 457)):
                record.printed_hours = int(hours)
        elif "التخصص" in whole and not (group or outside or record.major):
            record.major = line.text(130, 286)  # the name is printed to the right of this
        elif "المتطلب:" in whole:
            required, printed = line.number((340, 381)), line.number((230, 281))
            if required and printed:
                group = Requirement(name=line.text(445, 585), required_hours=int(required),
                                    printed_hours=int(printed), course_codes=[])
                record.requirements.append(group)
            last = {}
        elif "خارج" in whole and "الخطة" in whole:
            group, outside, last = None, True, {}
        elif group or outside:
            for side in (_RIGHT, _LEFT):
                code = line.number(side["code"])
                if len(code) >= 7:
                    code = str(int(code))
                    index = _add_course(record, line, side, code, known)
                    last[side["code"]] = (line.y, code, index)
                    if group:
                        group.course_codes.append(code)
                elif found := last.get(side["code"]):
                    y, code, index = found
                    if index is None or not 0 < line.y - y < 12:
                        continue  # not the second line of a course's name
                    same = line.number(side["name"])
                    if len(same) >= 7:
                        if outside:
                            copies[index] = str(int(same))
                    elif code not in known:
                        course = record.courses[index]
                        course.name = f"{course.name} {line.text(*side['name'])}".strip()

    # A course replaced by an equal one is printed twice, under both codes. Count it once.
    def attempt(course, code):
        return code, course.grade, course.status, course.term

    in_plan = {attempt(c, c.code) for i, c in enumerate(record.courses) if i not in copies}
    record.courses = [c for i, c in enumerate(record.courses)
                      if i not in copies or attempt(c, copies[i]) not in in_plan]
    return record


def _add_course(record, line, side, code, known) -> int | None:
    """Add the course if it was taken, and return its index. No grade means not taken yet."""
    mark = re.sub(r"\d", "", line.seen(side["mark"]))
    if not mark:
        return None
    credits = line.number(side["mark"])
    grade = None
    if "تدرس" in mark:
        status = CourseStatus.IN_PROGRESS
    elif "معفي" in mark or "ناجح" in mark:
        status = CourseStatus.EXEMPT
    else:
        grade = clean_grade(mark)
        status = CourseStatus.COMPLETED if grade in GRADES else CourseStatus.UNCLEAR
        grade = grade if grade in GRADES else None
    year = line.number(side["term"])
    season = next((n for word, n in _TERMS.items()
                   if word in line.seen(side["term"])), None)
    course = known.get(code)
    name = re.sub(r"\s+مك$", "", line.text(*side["name"]))
    record.courses.append(TakenCourse(
        code=code, name=course.name if course else name,
        credits=int(credits) if len(credits) == 1 else 0,
        grade=grade, status=status if credits else CourseStatus.UNCLEAR,
        # The university printed its name and hours, so it needs no catalog entry.
        outside_catalog=not course and len(credits) == 1 and status != CourseStatus.UNCLEAR,
        term=f"{year}-{season}" if len(year) == 4 and season else None))
    return len(record.courses) - 1
