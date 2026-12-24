"""Reads a study plan. Whatever is unclear becomes a Question, never a guess.

PDFs are read here without AI. Text outside the course table, such as the
student's name or a sentence that gives orders, is never stored or used.
"""
import re
from difflib import SequenceMatcher

import pymupdf

from ..ai.privacy import normalise
from ..i18n import NOT_IN_PLAN, ROWS_CHECKED, STUDYING, tr
from ..models import Course, CourseStatus, Question, StudentRecord, TakenCourse
from .tables import BadFile

GRADES = ["A+", "A", "A-", "B+", "B", "B-", "C+", "C", "C-", "D+", "D", "F", "W", "I", "P"]

# Table headings, in normalised spelling.
_COLUMNS = {
    "code": ("code", "course code", "course no", "course no.", "course number", "course",
             "الرمز", "رمز الماده", "رقم الماده"),
    "name": ("name", "course name", "title", "course title", "اسم الماده", "الماده"),
    "credits": ("credits", "credit hours", "hours", "cr", "cr.", "الساعات", "الساعات المعتمده"),
    "grade": ("grade", "mark", "التقدير", "العلامه"),
    "term": ("term", "semester", "الفصل", "الفصل الدراسي"),
}
_NEEDED = {"code", "grade"}  # a plan may leave out the other columns
_ARABIC_GRADES = str.maketrans("ابجده", "ABCDF")
_LOOKALIKES = str.maketrans("OoQIlSB", "0001158")


def read_plan(data: bytes, filename: str, catalog: list[Course]) -> StudentRecord:
    """Read a PDF plan. Images and scanned PDFs are not supported yet."""
    if not catalog:
        raise BadFile(tr("لم ترفع دائرة التسجيل فهرس المواد بعد",
                         "The registration office has not uploaded the course catalog yet"))
    if not data.startswith(b"%PDF"):
        if data.startswith((b"\x89PNG", b"\xff\xd8")):
            raise NotImplementedError("read_plan: images")
        if data.lstrip(b"\xef\xbb\xbf \r\n\t").startswith(b"<"):
            # The university site saves reports as .aspx, even its error pages.
            raise BadFile(tr(
                "هذا الملف صفحة ويب ولا توجد خطة بداخله. افتح الخطة في موقع الجامعة ونزّلها "
                "من جديد، أو احفظها PDF",
                "This file is a web page with no study plan in it. Open the plan on the "
                "university site and download it again, or save it as a PDF"))
        raise BadFile(tr("نوع الملف غير مدعوم. ارفع خطتك كملف PDF أو صورة PNG أو JPG",
                         "This file type is not supported. Upload a PDF, PNG or JPG"))
    try:
        with pymupdf.open(stream=data, filetype="pdf") as document:
            if document.needs_pass:
                raise BadFile(tr("الملف محمي بكلمة مرور. احفظ نسخة بدونها",
                                 "The file has a password. Save a copy without one"))
            pages = [(page.get_text("words"), page.find_tables().tables) for page in document]
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, RuntimeError):
        raise BadFile(tr("الملف تالف ولا يمكن فتحه. نزّله من جديد وجرّب",
                         "The file is damaged and cannot be opened. Download it again")) from None
    if not any(words for words, _ in pages):
        raise NotImplementedError("read_plan: scanned PDF")

    rows, columns = [], None
    for words, tables in pages:
        for table in tables:
            for row in table.rows:
                cells = [_cell_text(words, box) for box in row.cells]
                if heading := _find_columns(cells):
                    columns = heading
                elif columns and len(cells) > max(columns.values()):
                    rows.append({key: cells[i] for key, i in columns.items()})
    by_line = not rows
    rows = rows or _read_lines(pages, catalog)
    if not rows:
        raise BadFile(tr("لم نجد جدول مواد في هذا الملف. تأكد أنه خطتك الدراسية، أو أدخل موادك يدويًا",
                         "We found no course table in this file. Check that it is your study "
                         "plan, or enter your courses by hand"))

    record = build_record(rows, catalog)
    if by_line:
        record.questions.append(check_rows_question("lines"))
    record.printed_gpa, record.printed_hours = _printed_totals([w for w, _ in pages])
    return record


def clean_grade(text: str) -> str:
    """ب+ or +ب to B+. Anything that is not a letter grade stays as it is."""
    text = re.sub(r"\s", "", normalise(text)).upper()
    if found := re.fullmatch(r"([+-]?)([A-DFابجده])([+-]?)", text):
        return found[2].translate(_ARABIC_GRADES) + (found[1] or found[3])
    return text


# --- Reading the page ---

def _cell_text(words, box) -> str:
    """Words whose middle is inside the cell, line by line, right to left."""
    if box is None:
        return ""
    x0, y0, x1, y1 = box
    inside = [w for w in words if x0 < (w[0] + w[2]) / 2 < x1 and y0 < (w[1] + w[3]) / 2 < y1]
    return " ".join(w[4] for w in sorted(inside, key=lambda w: (round(w[1] / 5), -w[0])))


def check_rows_question(ident: str) -> Question:
    """For a reading that is less certain, so the student compares every row."""
    return Question(
        id=ident, options=[ROWS_CHECKED],
        text="قرأنا هذا الملف بدقة أقل من المعتاد. قارن كل صف بخطتك، وأضف أي مادة ناقصة.",
        text_en="This file was harder to read than usual. Compare every row with your plan "
                "and add any missing course.")


def _read_lines(pages, catalog) -> list[dict[str, str]]:
    """For a plan without table borders: one course on each line, found by its code.

    Two codes on one line are ambiguous, so such a page is not read at all.
    """
    known = {course.code for course in catalog}
    grades = {*GRADES, STUDYING}
    rows = []
    for words, _ in pages:
        lines: dict[int, list] = {}
        for word in words:
            lines.setdefault(round((word[1] + word[3]) / 2 / 5), []).append(word)
        for line in lines.values():
            texts = [normalise(w[4]).strip() for w in sorted(line, key=lambda w: w[0])]
            codes = [i for i, text in enumerate(texts)
                     if len(text) >= 4 and text.upper().translate(_LOOKALIKES) in known]
            if len(codes) > 1:
                return []
            if not codes:
                continue
            code = texts.pop(codes[0])
            marks = {clean_grade(t) for t in texts} & grades
            hours = [t for t in texts if re.fullmatch(r"\d", t)]
            terms = [t for t in texts if re.fullmatch(r"\d{4}-[12Ss]", t)]
            row = {"code": code, "grade": marks.pop() if len(marks) == 1 else "",
                   "term": terms[0] if len(terms) == 1 else ""}
            if len(hours) == 1:
                row["credits"] = hours[0]
            rows.append(row)
    return rows if len(rows) > 1 else []


def _find_columns(cells: list[str]) -> dict[str, int] | None:
    """Where each column is, if this row is the table's heading."""
    texts = [normalise(cell).lower().strip() for cell in cells]
    found = {
        key: i for i, text in enumerate(texts) for key, names in _COLUMNS.items() if text in names
    }
    return found if _NEEDED <= found.keys() else None


def _printed_totals(pages) -> tuple[float | None, int | None]:
    gpa = hours = None
    for words in pages:
        lines: dict[int, list] = {}
        for word in words:
            lines.setdefault(round((word[1] + word[3]) / 2 / 5), []).append(word)
        for line in lines.values():
            line.sort(key=lambda w: w[0])
            arabic = normalise(" ".join(w[4] for w in reversed(line)))
            english = normalise(" ".join(w[4] for w in line)).lower()
            if found := (re.search(r"المعدل التراكمي\s*:?\s*(\d\.\d+)", arabic)
                         or re.search(r"\bgpa\b\s*:?\s*(\d\.\d+)", english)):
                gpa = float(found[1])
            if found := (re.search(r"المنجزه\s*:?\s*(\d+)\b", arabic)
                         or re.search(r"(?:completed|earned)(?: credit)? hours\s*:?\s*(\d+)\b",
                                      english)):
                hours = int(found[1])
    return gpa, hours


# --- From rows to courses and questions ---

def build_record(rows: list[dict[str, str]], catalog: list[Course]) -> StudentRecord:
    """Rows of text (code, name, credits, grade, term) to a record.

    A question's id says what it is about: "row:3:grade" is the grade of
    record.courses[3]. apply_answers depends on this.
    """
    known = {course.code: course for course in catalog}
    courses: list[TakenCourse] = []
    questions: list[Question] = []

    def ask(index: int, field: str, text: str, text_en: str, options: list[str]):
        courses[index].status = CourseStatus.UNCLEAR
        questions.append(Question(id=f"row:{index}:{field}", text=text, text_en=text_en,
                                  options=options))

    for row in rows:
        code = re.sub(r"\s", "", normalise(row["code"]))
        grade = clean_grade(row["grade"])
        term = re.sub(r"\s", "", normalise(row.get("term", ""))).upper()
        has_credits = "credits" in row  # some plans have no such column
        printed = normalise(row.get("credits", "")).strip()
        if not (code or grade or printed):
            continue
        course = known.get(code)
        same = next((i for i, c in enumerate(courses) if course and c.code == code
                     and c.term == term), None)
        if same is not None:
            if grade != courses[same].grade and f"row:{same}:grade" not in {q.id for q in questions}:
                options = [g for g in (courses[same].grade, grade) if g in GRADES]
                courses[same].grade = None
                ask(same, "grade", f"المادة {code} ({course.name}) مكررة في الفصل {term} "
                    "بتقديرين. ما التقدير الصحيح؟",
                    f"{code} ({course.name}) appears twice in {term} with two grades. "
                    "Which one is right?", options)
            continue

        index = len(courses)
        label = f"{code} ({course.name})" if course else code[:20] or "—"
        courses.append(TakenCourse(
            code=code[:20],
            name=course.name if course else "",
            credits=course.credits if course else int(printed) if printed in set("0123456789") else 0,
            grade=grade if grade in GRADES else None,
            status=CourseStatus.IN_PROGRESS if grade == STUDYING else CourseStatus.COMPLETED,
            term=term if re.fullmatch(r"\d{4}-[12S]", term) else None,
        ))
        if not course:
            close = _close_courses(code, row.get("name", ""), catalog)
            ask(index, "code", f"الرمز {label} غير موجود في فهرس المواد. أي مادة تقصد؟",
                f"The code {label} is not in the course catalog. Which course is it?",
                [c.code for c in close] + [NOT_IN_PLAN])
        elif has_credits and printed != str(course.credits):
            ask(index, "credits", f"ساعات المادة {label} في خطتك «{printed[:10]}» وفي فهرس المواد "
                f"{course.credits}. اختر ساعات الفهرس إن كانت صحيحة.",
                f"Your plan gives {label} «{printed[:10]}» hours. The catalog says "
                f"{course.credits}. Choose the catalog hours if they are right.",
                [str(course.credits)])
        if grade not in GRADES and grade != STUDYING:
            ask(index, "grade", f"تقدير المادة {label} غير واضح. ما هو؟",
                f"The grade of {label} is not readable. What is it?", GRADES + [STUDYING])

    # Without its term, we cannot tell which attempt at a course is the last.
    codes = [c.code for c in courses]
    for index, course in enumerate(courses):
        if course.term is None and codes.count(course.code) > 1:
            ask(index, "term", f"في أي فصل أخذت المادة {course.code} ({course.name}) "
                f"بتقدير {course.grade or 'غير واضح'}؟ اكتبه مثل 2025-1",
                f"In which term did you take {course.code} ({course.name}) with "
                f"{course.grade or 'an unclear grade'}? Write it like 2025-1", [])
    return StudentRecord(courses=courses, questions=questions)


def _close_courses(code: str, name: str, catalog: list[Course]) -> list[Course]:
    """Courses the student may mean: one character away, or with the same name."""
    fixed = code.translate(_LOOKALIKES)
    words = sorted(normalise(name).split())
    return [
        course for course in catalog
        if course.code == fixed
        or _one_change(course.code, fixed)
        or (words and words == sorted(normalise(course.name).split()))
    ][:5]


def _one_change(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1 or len(b) < 5:
        return False
    same = sum(block.size for block in SequenceMatcher(None, a, b, False).get_matching_blocks())
    return max(len(a), len(b)) - same == 1


# --- The student's answers ---

def apply_answers(
    record: StudentRecord, answers: dict[str, str], catalog: list[Course]
) -> StudentRecord:
    """Put answers ({question id: answer}) into the record. Then calculate_totals.

    Raises BadFile, with a message for the student, if an answer cannot be used.
    A course answered with NOT_IN_PLAN is kept as printed, outside the catalog. It
    stays UNCLEAR if its credit hours could not be read.
    """
    record = record.model_copy(deep=True)
    known = {course.code: course for course in catalog}
    for question in record.questions:
        answer = answers.get(question.id, "").strip()
        if not answer:
            continue
        if question.options and answer not in question.options:
            raise BadFile(tr(f"اختر إجابة من القائمة: {question.text}",
                             f"Choose an answer from the list: {question.text_en}"))
        if found := re.fullmatch(r"row:(\d+):(\w+)", question.id):
            course = record.courses[int(found[1])]
            if found[2] == "code" and answer != NOT_IN_PLAN:
                course.code, course.name = answer, known[answer].name
                course.credits = known[answer].credits
            elif found[2] == "grade":
                course.grade = None if answer == STUDYING else answer
            elif found[2] == "term":
                answer = normalise(answer).upper()
                if not re.fullmatch(r"\d{4}-[12S]", answer):
                    raise BadFile(tr("اكتب الفصل مثل 2025-1", "Write the term like 2025-1"))
                course.term = answer
        question.answer = answer

    given = {question.id: question.answer for question in record.questions}
    for index, course in enumerate(record.courses):
        mine = {key: value for key, value in given.items() if key.startswith(f"row:{index}:")}
        if mine and None not in mine.values():
            if NOT_IN_PLAN in mine.values():
                if not course.credits:
                    continue
                course.outside_catalog = True
            studying = mine.get(f"row:{index}:grade") == STUDYING or (
                course.grade is None and f"row:{index}:grade" not in mine)
            course.status = CourseStatus.IN_PROGRESS if studying else CourseStatus.COMPLETED
    return record
