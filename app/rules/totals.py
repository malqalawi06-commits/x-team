from decimal import Decimal, ROUND_HALF_UP

from ..i18n import ACCEPT
from ..models import CourseStatus, Question, StudentRecord

# Hundredths of a point. A+ = 4.0 and A = 3.75 are the team's decision.
# The rest is article 15 of the guide, which has A = 4.0 and no A+.
POINTS = {"A+": 400, "A": 375, "A-": 370, "B+": 330, "B": 300, "B-": 270,
          "C+": 230, "C": 200, "C-": 170, "D+": 130, "D": 100, "F": 0}


def outcomes(record):
    """Latest final grade per code. Preserve plan order when terms are missing."""
    latest = {}
    for row in record.courses:
        grade = (row.grade or "").strip().upper()
        if row.status == CourseStatus.EXEMPT:
            grade = "P"
        elif row.status != CourseStatus.COMPLETED or (grade != "P" and grade not in POINTS):
            continue
        old = latest.get(row.code)
        if old and old[0] and row.term and row.term < old[0]:
            continue
        latest[row.code] = row.term, grade, row.credits
    return {code: (grade, hours) for code, (_, grade, hours) in latest.items()}


def calculate_totals(record: StudentRecord) -> StudentRecord:
    rows = outcomes(record).values()
    record.completed_hours = sum(h for g, h in rows if g != "F")
    hours = sum(h for g, h in rows if g in POINTS)
    points = sum(POINTS[g] * h for g, h in rows if g in POINTS)
    record.gpa = float((Decimal(points) / (100 * hours)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)) if hours else None
    record.on_probation = bool(hours and points < 200 * hours)

    discrepancies = []
    if record.printed_gpa is not None and record.gpa != record.printed_gpa:
        text = (f"المعدل المطبوع في خطتك {record.printed_gpa}، والمحسوب من علاماتك "
                f"{record.gpa}. ")
        text_en = (f"Your plan prints a GPA of {record.printed_gpa}. Your grades give "
                   f"{record.gpa}. ")
        if any(g in ("A+", "A") for g, _ in rows):
            text += "نحسب A+ = 4.0 و A = 3.75، وقد تستخدم خطتك سلمًا آخر. "
            text_en += "We count A+ as 4.0 and A as 3.75. Your plan may use another scale. "
        discrepancies.append(Question(
            id="rules-gpa", text=text + "راجع العلامات في الجدول.",
            text_en=text_en + "Check the grades in the table.", options=[ACCEPT],
        ))
    if record.printed_hours is not None and record.printed_hours != record.completed_hours:
        discrepancies.append(Question(
            id="rules-hours",
            text=(
                f"الساعات المنجزة المطبوعة {record.printed_hours}، "
                f"والمحسوبة {record.completed_hours}. "
                "تأكد من عدم وجود صف ناقص أو زائد."
            ),
            text_en=(
                f"Your plan prints {record.printed_hours} completed hours. The rows give "
                f"{record.completed_hours}. Check for a missing or extra row."
            ),
            options=[ACCEPT],
        ))

    totals_question_ids = {"rules-gpa", "rules-hours"}
    previous = {q.id: q for q in record.questions if q.id in totals_question_ids}
    record.questions = [q for q in record.questions if q.id not in totals_question_ids]
    for question in discrepancies:
        old = previous.get(question.id)
        record.questions.append(old if old and old.text == question.text else question)
    return record
