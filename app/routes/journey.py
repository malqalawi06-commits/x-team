"""Where the student is in the six steps, and what each step may use."""
from functools import wraps

from flask import flash, redirect, url_for

from .. import db
from ..files.plan import GRADES as PLAN_GRADES
from ..i18n import EXEMPT, EXEMPT_CHECKED, STUDYING, tr
from ..models import CourseStatus, Question, StudentRecord
from ..rules.totals import calculate_totals

GRADES = [*PLAN_GRADES, STUDYING, EXEMPT]


def grade_label(course) -> str:
    return {"exempt": EXEMPT, "in_progress": STUDYING}.get(course.status, course.grade or "")


def reconcile(record: StudentRecord, catalog):
    """Recalculate the totals and list what still blocks confirmation.

    Returns (record, general problems, {row index: problems}).
    """
    record.confirmed = False
    record = calculate_totals(record)
    known = {c.code: c for c in catalog}
    general, rows = [], {}
    asked = {int(q.id.split(":")[1]) for q in record.questions
             if q.id.startswith("row:") and not q.answer}

    # Courses kept outside the catalog count too: a plan of only those is for another catalog.
    checked = [c for c in record.courses if c.status != CourseStatus.EXEMPT]
    unknown = sum(c.code not in known for c in checked)
    wrong_catalog = bool(catalog) and unknown >= 5 and unknown * 2 > len(checked)
    if wrong_catalog:
        general.append(tr(
            f"{unknown} من {len(checked)} مادة في خطتك غير موجودة في فهرس المواد المنشور. "
            "غالبًا الفهرس لبرنامج آخر. راجع دائرة التسجيل قبل المتابعة.",
            f"{unknown} of {len(checked)} courses in your plan are not in the published catalog. "
            "It is probably for another programme. Contact the registration office."))
    for i, c in enumerate(record.courses):
        if i in asked:
            continue  # the question itself is shown in the row
        problems = rows.setdefault(i, [])
        if c.status == CourseStatus.UNCLEAR and c.outside_catalog is False and c.code \
                and c.code not in known and not c.credits:
            problems.append(tr("لم نقرأ ساعات هذه المادة. اختر رمزًا من الفهرس أو احذف الصف",
                               "Its credit hours are unreadable. Choose a catalog code or "
                               "delete the row"))
        elif c.status == CourseStatus.UNCLEAR or (
                c.status == CourseStatus.COMPLETED and c.grade not in PLAN_GRADES):
            problems.append(tr("اختر الرمز والتقدير", "Choose the code and grade"))
        elif c.code in known and c.credits != known[c.code].credits:
            problems.append(tr(
                f"الساعات في خطتك {c.credits} وفي الفهرس {known[c.code].credits}",
                f"Your plan says {c.credits} hours. The catalog says {known[c.code].credits}"))
        elif (catalog and c.code not in known and c.status != CourseStatus.EXEMPT
              and not c.outside_catalog and not wrong_catalog):
            problems.append(tr("الرمز غير موجود في الفهرس", "The code is not in the catalog"))
    rows = {i: problems for i, problems in rows.items() if problems}

    old = {q.id: q for q in record.questions}
    record.questions = [q for q in record.questions if not q.id.startswith("review:")]
    if any(c.code not in known and c.status == CourseStatus.EXEMPT for c in record.courses):
        question = Question(
            id="review:exempt", options=[EXEMPT_CHECKED],
            text="في خطتك مواد معفى منها وغير موجودة في الفهرس. تُحسب ساعاتها فقط.",
            text_en="Your plan has exempt courses that are not in the catalog. "
                    "Only their hours count.")
        previous = old.get(question.id)
        if previous and previous.answer == EXEMPT_CHECKED:
            question.answer = EXEMPT_CHECKED
        record.questions.append(question)
    return record, general, rows


def is_ready(record, general, rows) -> bool:
    return bool(record and record.courses and not general and not rows
                and all(q.answer for q in record.questions))


def load_review(catalog):
    """My record with fresh totals. It stays confirmed only if nothing changed."""
    record = db.load_my_record()
    if not record:
        return None, [], {}
    was, before = record.confirmed, (record.gpa, record.completed_hours, record.on_probation)
    record, general, rows = reconcile(record, catalog)
    record.confirmed = (was and is_ready(record, general, rows)
                        and before == (record.gpa, record.completed_hours, record.on_probation))
    return record, general, rows


def confirmed_record() -> StudentRecord | None:
    record, *_ = load_review(db.load_catalog())
    return record if record and record.confirmed else None


def needs_record(view):
    """The view gets the confirmed record. Without one, back to the review step."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        record = confirmed_record()
        if not record:
            flash(tr("أكّد سجلك الأكاديمي أولًا", "Confirm your academic record first"))
            return redirect(url_for("record.review" if db.load_my_record() else "record.upload"))
        return view(record, *args, **kwargs)
    return wrapped


def steps(endpoint: str) -> list[dict]:
    """The progress bar. A step is a link only when it can be opened."""
    record, planning = db.load_my_record(), db.load_my_planning()
    confirmed = bool(record and confirmed_record())
    ready = confirmed and planning.ready
    chosen = ready and bool(planning.chosen)
    parts = [  # endpoint, title, can be opened, is finished
        ("record.upload", tr("رفع السجل الأكاديمي", "Upload Academic Record"), True, bool(record)),
        ("record.review", tr("مراجعة السجل", "Review Record"), bool(record), confirmed),
        ("planning.courses", tr("المواد المتاحة", "Eligible Courses"), confirmed, confirmed),
        ("planning.preferences", tr("تفضيلات الجدول", "Schedule Preferences"), confirmed, ready),
        ("planning.schedules", tr("الجداول المقترحة", "Generated Schedules"), ready, chosen),
        ("planning.review", tr("المراجعة النهائية", "Final Review"), chosen,
         chosen and planning.finalized),
    ]
    return [{"number": n, "endpoint": name, "title": title, "open": is_open, "done": done,
             "current": name == endpoint}
            for n, (name, title, is_open, done) in enumerate(parts, 1)]


def next_step() -> str:
    """The first unfinished step, for "continue" links."""
    for step in steps(""):
        if step["endpoint"] == "planning.courses":
            continue  # nothing to finish there
        if not step["done"]:
            return step["endpoint"]
    return "planning.review"
