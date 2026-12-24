import csv
import io
import re

from ..i18n import tr
from ..models import Course, Day, Meeting, Section


_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "0123456789" * 2)


class BadFile(ValueError):
    """Safe, actionable feedback for uploads."""


def rows(data, required, title):
    try:
        reader = csv.DictReader(
            io.StringIO(data.decode("utf-8-sig"), newline=""), strict=True
        )
        fields = [key.strip().lower() for key in reader.fieldnames or []]
        missing = required.difference(fields)
        if missing or len(set(fields)) != len(fields):
            raise BadFile(_wrong_columns(fields, missing, title))
        reader.fieldnames = fields
        for row in reader:
            if None in row or None in row.values():
                raise BadFile(tr(f"عدد الحقول غير صحيح في السطر {reader.line_num}",
                                 f"Line {reader.line_num} has the wrong number of fields"))
            yield reader.line_num, {
                k: v.strip() if k == "name" else v.strip().translate(_DIGITS)
                for k, v in row.items()
            }
    except (UnicodeError, csv.Error) as exc:
        raise BadFile(tr("تعذرت قراءة الملف. احفظه بصيغة CSV وترميز UTF-8",
                         "The file could not be read. Save it as CSV with UTF-8 encoding")
                      ) from exc


def _wrong_columns(fields, missing, title):
    if {"section", "days", "start"} <= set(fields):
        looks = tr("يبدو أن هذا جدول الشعب. ارفعه في خانة جدول الشعب.",
                   "This looks like the timetable. Upload it in the timetable box.")
    elif {"difficulty", "prerequisites"} <= set(fields):
        looks = tr("يبدو أن هذا فهرس المواد. ارفعه في خانة فهرس المواد.",
                   "This looks like the course catalog. Upload it in the catalog box.")
    else:
        looks = ""
    if missing:
        names = ", ".join(sorted(missing))
        problem = tr(f"أعمدة ناقصة: {names}.", f"Missing columns: {names}.")
    else:
        problem = tr("يوجد عمود مكرر.", "A column appears twice.")
    return f"{title()}. {looks} {problem}".replace("  ", " ")


def parts(value):
    return [s for s in re.split(r"[,;|\s]+", value) if s]


def read_catalog(data: bytes) -> list[Course]:
    result, seen = [], set()
    for line, row in rows(
        data, {"code", "name", "credits", "difficulty", "prerequisites"},
        lambda: tr("ملف فهرس المواد غير صحيح", "This is not a valid course catalog"),
    ):
        code = row["code"]
        if not code or not row["name"] or code in seen:
            raise BadFile(tr(f"السطر {line}: الاسم أو الرمز مفقود، أو الرمز مكرر",
                             f"Line {line}: the name or code is missing, or the code is repeated"))
        seen.add(code)
        pre, hours = [], 0
        try:
            for item in parts(row["prerequisites"]):
                if re.fullmatch(r"\d+CH", item, re.IGNORECASE):
                    hours = max(hours, int(item[:-2]))
                else:
                    pre.append(item)
            result.append(
                Course(
                    code=code,
                    name=row["name"],
                    credits=int(row["credits"]),
                    difficulty=int(row["difficulty"]),
                    min_completed_hours=hours,
                    prerequisites=pre,
                    corequisites=parts(row.get("corequisites", "")),
                    year=int(row["year"]) if row.get("year") else None,
                )
            )
        except ValueError as exc:
            raise BadFile(tr(f"السطر {line}: الساعات والسنة أرقام، والصعوبة من 1 إلى 5",
                             f"Line {line}: credits and year must be numbers and difficulty 1 to 5")
                          ) from exc
    if not result:
        raise BadFile(tr("فهرس المواد فارغ", "The course catalog is empty"))
    return result


def minutes(value):
    if not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", value):
        raise ValueError
    h, m = map(int, value.split(":"))
    return h * 60 + m


def read_timetable(data: bytes, catalog: list[Course]) -> list[Section]:
    result, terms = {}, set()
    required = {"code", "section", "name", "credits", "days", "start", "end"}
    for line, row in rows(
        data, required, lambda: tr("ملف جدول الشعب غير صحيح", "This is not a valid timetable")
    ):
        key = row["code"], row["section"]
        if not all(key) or not row["name"] or key in result:
            raise BadFile(tr(f"السطر {line}: شعبة مكررة، أو ينقصها رمز أو رقم أو اسم",
                             f"Line {line}: the section is repeated, or has no code, number or name"))
        if row.get("term"):
            terms.add(row["term"])
        if len(terms) > 1:
            raise BadFile(tr(f"السطر {line}: الملف يحتوي أكثر من فصل دراسي",
                             f"Line {line}: the file holds more than one semester"))
        meetings = []
        try:
            if row["days"] or row["start"] or row["end"]:
                start, end = minutes(row["start"]), minutes(row["end"])
                days = parts(row["days"])
                if end <= start or not days or len(set(days)) != len(days):
                    raise ValueError
                meetings = [
                    Meeting(day=Day(d.lower()), start=start, end=end) for d in days
                ]
            seats = int(row["seats"]) if row.get("seats") else None
            if seats is not None and seats < 0:
                raise ValueError
            result[key] = Section(
                course_code=key[0],
                section_id=key[1],
                name=row["name"],
                credits=int(row["credits"]),
                room=row.get("room") or None,
                seats=seats,
                meetings=meetings,
            )
        except ValueError as exc:
            raise BadFile(tr(
                f"السطر {line}: تحقق من الأيام والأوقات والساعات والمقاعد",
                f"Line {line}: check the days, times, credits and seats")) from exc
    if not result:
        raise BadFile(tr("جدول الشعب فارغ", "The timetable is empty"))
    if catalog and not {c.code for c in catalog} & {code for code, _ in result}:
        raise BadFile(tr(
            "لا توجد أي مادة من هذا الجدول في فهرس المواد المرفوع. ارفع الفهرس الخاص بهذا الجدول أولًا",
            "None of these sections match the uploaded catalog. Upload the catalog that belongs "
            "to this timetable first"))
    return list(result.values())
