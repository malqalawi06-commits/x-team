"""Local plan readers and no-key request and guide search. No network calls."""

import re
import unicodedata
from collections import defaultdict

from ..ai.guide import get_article, load_guide
from ..ai.privacy import normalise
from ..files.plan import GRADES, clean_grade
from ..files.tables import BadFile
from ..models import (
    CourseStatus,
    Day,
    Requirement,
    ScheduleRequest,
    StudentRecord,
    TakenCourse,
    Wishes,
)

DAYS = {
    "sun": "الأحد",
    "mon": "الاثنين",
    "tue": "الثلاثاء",
    "wed": "الأربعاء",
    "thu": "الخميس",
    "fri": "الجمعة",
    "sat": "السبت",
}


def search(question):
    text = normalise(question).lower()
    keys = {
        3: ["الحد الادني", "minimum"],
        4: ["الحد الاعلي", "maximum", "18 ساع", "21 ساع", "overload"],
        5: ["انذار", "probation"],
        6: ["متطلب سابق", "المتطلب السابق", "prerequisite"],
        7: ["متزامن", "corequisite"],
        9: ["تعارض", "overlap", "clash"],
        10: ["مقعد", "مقاعد", "seats"],
        11: ["صعوب", "صعب", "hard courses"],
        12: ["اعاده", "اعيد", "repeat"],
        13: ["انسحاب", "withdraw"],
        14: ["غير مكتمل", "incomplete"],
        15: ["سلم", "gpa", "حساب المعدل"],
        16: ["السحب والاضافه", "add/drop"],
        17: ["تخرج", "graduation"],
        18: ["مرشد", "advisor"],
        20: ["خصوصي", "privacy"],
    }
    return [
        get_article(n)
        for n, article in load_guide().items()
        if normalise(article.title) in text or any(k in text for k in keys.get(n, []))
    ][:3]


def parse(text, catalog):
    def blank():
        return Wishes(
            target_hours=None,
            earliest_start=None,
            latest_end=None,
            free_days=[],
            wanted_courses=[],
            avoided_courses=[],
        )

    hard, soft = blank(), blank()
    unknown = []
    text = re.sub(
        r"[,،]\s*(?=if possible|if you can|اذا بتقدر|اذا امكن)",
        " ",
        normalise(text).lower(),
    )
    for part in re.split(r"[,،;.\n]|\band\b| و(?=ما |بد|الخ|يفضل)", text):
        part = part.strip()
        if not part:
            continue
        w = (
            soft
            if re.search("اذا بتقدر|اذا امكن|يفضل|if possible|prefer|if you can", part)
            else hard
        )
        found = False
        hours = re.search(r"\b(\d+)\s*(?:ساع|credit|hours?|hrs?)", part)
        if hours:
            if w.target_hours is not None and w.target_hours != int(hours[1]):
                unknown.append(part)
            w.target_hours = int(hours[1])
            found = True
        if re.search(r"(?:الساعه|at|no|avoid|بدون|قبل|before)\s*0?8\b|\b8\s*am", part):
            w.earliest_start = "09:00"
            found = True
        for day, name in DAYS.items():
            if normalise(name) in part or re.search(r"\b" + day + r"\w*\b", part):
                if re.search("فاضي|عطله|بدون|free|off|avoid|no ", part):
                    w.free_days.append(Day(day))
                    found = True
                else:
                    unknown.append(part)
        for c in catalog:
            if c.code.lower() in part or normalise(c.name).lower() in part:
                target = (
                    w.avoided_courses
                    if re.search("بدون|ما بدي|avoid|without", part)
                    else w.wanted_courses
                )
                target.append(c.code)
                found = True
        if not found:
            unknown.append(part)
    return ScheduleRequest(conditions=hard, preferences=soft, not_understood=unknown)


def render_scan(data):
    """Rasterize just one portrait transcript at the OCR adapter's input size."""
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as document:
        if len(document) != 1:
            raise BadFile("ارفع كشفًا مصورًا من صفحة واحدة أو استخدم الإدخال اليدوي")
        page = document[0]
        if not page.rect.height or not 0.68 < page.rect.width / page.rect.height < 0.74:
            raise BadFile("الصورة لا تطابق نموذج كشف المواد الطولي")
        scale = 1764 / page.rect.height
        pix = page.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY
        )
        return pix.tobytes("png")


def pdf_record(data, catalog):
    try:
        from .scans import scan

        return scan(data, catalog)
    except BadFile:
        raise
    except (ImportError, OSError, ValueError) as exc:
        raise BadFile(
            "تعذرت قراءة الصورة. استخدم كشف PDF نصيًا أو أدخل السجل يدويًا."
        ) from exc


def read_report(data, catalog, error):
    """Accept only the known report layout when the agent rejects the upload."""
    import pymupdf

    if not data.startswith(b"%PDF"):
        raise error
    courses = {c.code: c for c in catalog}
    record = StudentRecord(courses=[])
    try:
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or not 1 <= len(doc) <= 12:
                raise error
            words = [
                (round(x), round(y), unicodedata.normalize("NFKC", word))
                for x, y, _, _, word, *_ in doc[0].get_text("words")
            ]
        if not any("المتطلب:" in word for _, _, word in words):
            raise error
        report(words, courses, record)
    except BadFile:
        raise
    except (RuntimeError, ValueError, IndexError, KeyError, StopIteration) as exc:
        raise error from exc
    if not record.courses:
        raise error
    return record


def report(words, courses, record):
    """Two-column report. Its numbers are usually stored backwards, so ٧٧٠ is 077.

    The catalog tells which way this file stores them.
    """
    codes = [w for _, _, w in words if w.isdigit() and len(w) >= 7]
    forward = sum(str(int(w)) in courses for w in codes)
    backward = sum(str(int(w[::-1])) in courses for w in codes)
    step = 1 if forward > backward else -1

    rows = defaultdict(list)
    for x, y, w in words:
        rows[y].append((x, w))
    for y, row in sorted(rows.items()):
        if any("التراكمي" in w for _, w in row):
            record.printed_gpa = float(
                next(w for _, w in row if "٫" in w)[::step].replace("٫", ".")
            )
            record.printed_hours = int(
                next(w for x, w in row if 420 < x < 445 and w.isdigit())[::step]
            )
        if any("المتطلب:" in w for _, w in row):
            hours = [int(w[::step]) for _, w in row if w.isdigit()]
            group = Requirement(
                name=" ".join(w for x, w in row if 445 < x < 579),
                required_hours=hours[0],
                printed_hours=hours[1],
                course_codes=[],
            )
            record.requirements.append(group)
        if not record.requirements:
            continue
        for x, w in row:
            if not w.isdigit() or len(w) < 7 or not (x > 555 or 275 < x < 320):
                continue
            code = str(int(w[::step]))
            group.course_codes.append(code)
            left = 370 if x > 555 else 95
            field = "".join(t for a, t in row if left < a < left + 42)
            if not field:
                continue
            c = courses.get(code)
            credits = int(
                next(t for a, t in row if left + 42 <= a <= left + 50 and t.isdigit())
            )
            grade = None
            if "تدرس" in field:
                status = CourseStatus.IN_PROGRESS
            elif "معفى" in field or "ناجح" in field:
                status = CourseStatus.EXEMPT
            else:
                grade = clean_grade(field)
                status = (
                    CourseStatus.COMPLETED if grade in GRADES else CourseStatus.UNCLEAR
                )
            record.courses.append(
                TakenCourse(
                    code=code,
                    name=c.name if c else "",
                    credits=credits,
                    grade=grade,
                    status=status,
                )
            )
