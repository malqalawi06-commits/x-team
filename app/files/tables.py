import csv
import io
import re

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
            raise BadFile(
                f"ملف {title} غير صحيح. راجع الأعمدة المكررة أو الناقصة: {', '.join(sorted(missing))}"
            )
        reader.fieldnames = fields
        for row in reader:
            if None in row or None in row.values():
                raise BadFile(f"عدد الحقول غير صحيح في السطر {reader.line_num}")
            yield reader.line_num, {
                k: v.strip() if k == "name" else v.strip().translate(_DIGITS)
                for k, v in row.items()
            }
    except (UnicodeError, csv.Error) as exc:
        raise BadFile("تعذر قراءة الملف. استخدم CSV بترميز UTF-8") from exc


def parts(value):
    return [s for s in re.split(r"[,;|\s]+", value) if s]


def read_catalog(data: bytes) -> list[Course]:
    result, seen = [], set()
    for line, row in rows(
        data, {"code", "name", "credits", "difficulty", "prerequisites"}, "فهرس المواد"
    ):
        code = row["code"]
        if not code or not row["name"] or code in seen:
            raise BadFile(f"السطر {line}: الاسم أو الرمز مفقود أو الرمز مكرر")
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
                )
            )
        except ValueError as exc:
            raise BadFile(f"السطر {line}: راجع الساعات والصعوبة (1–5)") from exc
    if not result:
        raise BadFile("فهرس المواد فارغ")
    return result


def minutes(value):
    if not re.fullmatch(r"(?:[01]?\d|2[0-3]):[0-5]\d", value):
        raise ValueError
    h, m = map(int, value.split(":"))
    return h * 60 + m


def read_timetable(data: bytes, catalog: list[Course]) -> list[Section]:
    result, terms = {}, set()
    required = {"code", "section", "name", "credits", "days", "start", "end"}
    for line, row in rows(data, required, "جدول الشعب"):
        key = row["code"], row["section"]
        if not all(key) or not row["name"] or key in result:
            raise BadFile(f"السطر {line}: شعبة مكررة أو بيانات تعريف ناقصة")
        if row.get("term"):
            terms.add(row["term"])
        if len(terms) > 1:
            raise BadFile(f"السطر {line}: اختر فصلًا واحدًا")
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
            raise BadFile(
                f"السطر {line}: تحقق من الأيام والتوقيت والساعات والمقاعد"
            ) from exc
    if not result:
        raise BadFile("جدول الشعب فارغ")
    return list(result.values())
