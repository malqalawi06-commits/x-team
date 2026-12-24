from decimal import Decimal, ROUND_HALF_UP

from ..models import CourseStatus, Question, StudentRecord

# Tenths of a point, article 15. A+ is provisional for imported plans.
POINTS = {"A+": 40, "A": 40, "A-": 37, "B+": 33, "B": 30, "B-": 27,
          "C+": 23, "C": 20, "C-": 17, "D+": 13, "D": 10, "F": 0}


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
    record.gpa = float((Decimal(points) / (10 * hours)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)) if hours else None
    record.on_probation = bool(hours and points < 20 * hours)

    discrepancies = []
    if record.printed_gpa is not None and record.gpa != record.printed_gpa:
        message = f"المعدل المطبوع {record.printed_gpa} والمحسوب {record.gpa} وفق المادة 15. "
        if any(g == "A+" for g, _ in rows):
            message += "اعتُبر A+ مؤقتًا 4 لغيابه عن السلم. "
        discrepancies.append(Question(
            id="rules-gpa", text=message + "هل تؤكد العلامات وسلم التقديرات؟",
        ))
    if record.printed_hours is not None and record.printed_hours != record.completed_hours:
        discrepancies.append(Question(
            id="rules-hours",
            text=(
                f"الساعات المنجزة المطبوعة {record.printed_hours}، "
                f"والمحسوبة {record.completed_hours}. "
                "هل تؤكد عدد الساعات المنجزة في الخطة؟"
            ),
        ))

    totals_question_ids = {"rules-gpa", "rules-hours"}
    previous = {q.id: q for q in record.questions if q.id in totals_question_ids}
    record.questions = [q for q in record.questions if q.id not in totals_question_ids]
    for question in discrepancies:
        old = previous.get(question.id)
        record.questions.append(old if old and old.text == question.text else question)
    return record
