from decimal import Decimal, ROUND_HALF_UP

from ..models import CourseStatus, Question, StudentRecord

# Hundredths of a point, using the Hashemite University scale.
POINTS = {
    "A+": 400, "A": 375, "A-": 350, "B+": 325, "B": 300, "B-": 275,
    "C+": 250, "C": 225, "C-": 200, "D+": 175, "D": 150, "F": 0,
}
ARABIC_GRADES = str.maketrans({"أ": "A", "ا": "A", "ب": "B", "ج": "C", "د": "D", "ه": "F", "ـ": None})


def outcomes(record):
    """Keep the best graded attempt, honoring a current pass-only or exempt result."""
    latest = {}
    best = {}
    for row in record.courses:
        grade = (row.grade or "").strip().upper().translate(ARABIC_GRADES).strip()
        if grade.startswith(("+", "-")):
            grade = grade[1:] + grade[0]
        if row.status == CourseStatus.EXEMPT:
            grade = "P"
        elif row.status != CourseStatus.COMPLETED or (grade != "P" and grade not in POINTS):
            continue
        old = latest.get(row.code)
        if not old or not old[0] or not row.term or row.term >= old[0]:
            latest[row.code] = row.term, grade, row.credits
        if grade in POINTS:
            previous_best = best.get(row.code)
            if previous_best is None or POINTS[grade] > POINTS[previous_best[0]]:
                best[row.code] = grade, row.credits

    selected = {}
    for code, (_, grade, credits) in latest.items():
        # Keep the latest attempt on ties, including its recorded credits.
        if grade == "P" or POINTS[grade] == POINTS[best[code][0]]:
            selected[code] = grade, credits
        else:
            selected[code] = best[code]
    return selected


def calculate_totals(record: StudentRecord) -> StudentRecord:
    rows = outcomes(record).values()
    record.completed_hours = sum(h for g, h in rows if g != "F")
    hours = sum(h for g, h in rows if g in POINTS)
    points = sum(POINTS[g] * h for g, h in rows if g in POINTS)
    record.gpa = float((Decimal(points) / (100 * hours)).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP)) if hours else None
    record.on_probation = bool(hours and points < 2 * 100 * hours)

    discrepancies = []
    if record.printed_gpa is not None and record.gpa != record.printed_gpa:
        message = f"المعدل المطبوع {record.printed_gpa} والمحسوب {record.gpa} وفق المادة 15. "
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
