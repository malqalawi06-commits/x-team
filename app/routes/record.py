"""Steps 1 and 2: upload the study plan, then review and confirm what was read."""
from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import db
from ..ai.privacy import normalise
from ..files.plan import apply_answers
from ..files.reader import read_upload
from ..files.tables import BadFile
from ..i18n import EXEMPT, STUDYING, tr
from ..models import CourseStatus, StudentRecord, TakenCourse
from .auth import role_required
from .journey import GRADES, grade_label, is_ready, load_review, reconcile

bp = Blueprint("record", __name__, url_prefix="/record")
MAX_ROWS = 150


def _reset_planning():
    """A new or changed record makes an earlier schedule choice out of date."""
    planning = db.load_my_planning()
    planning.chosen, planning.finalized, planning.recommended = [], False, None
    db.save_my_planning(planning)


@bp.route("/upload", methods=["GET", "POST"])
@role_required("student")
def upload():
    catalog = db.load_catalog()
    if request.method == "GET":
        return render_template("upload.html", catalog=catalog, record=db.load_my_record())
    file = request.files.get("plan")
    try:
        if not catalog:
            raise BadFile(tr("لم تنشر دائرة التسجيل بيانات هذا الفصل بعد",
                             "The registration office has not published this semester yet"))
        if not file or not file.filename:
            raise BadFile(tr("اختر ملفًا أولًا", "Choose a file first"))
        record, *_ = reconcile(read_upload(file.read(), file.filename, catalog), catalog)
    except BadFile as error:
        flash(str(error))
        return redirect(url_for("record.upload"))
    db.save_my_record(record)
    _reset_planning()
    return redirect(url_for("record.review"))


@bp.post("/manual")
@role_required("student")
def manual():
    """Start an empty record to fill in by hand. Never replaces an existing one."""
    if not db.load_my_record():
        db.save_my_record(StudentRecord(courses=[]))
    return redirect(url_for("record.review"))


@bp.route("/review", methods=["GET", "POST"])
@role_required("student")
def review():
    catalog = db.load_catalog()
    if not db.load_my_record():
        flash(tr("ارفع خطتك الدراسية أولًا", "Upload your study plan first"))
        return redirect(url_for("record.upload"))
    if request.method == "POST":
        try:
            record = _apply_form(db.load_my_record(), catalog)
        except BadFile as error:
            flash(str(error))
            return redirect(url_for("record.review"))
        record, general, rows = reconcile(record, catalog)
        confirm = request.form.get("action") == "confirm"
        record.confirmed = confirm and is_ready(record, general, rows)
        db.save_my_record(record)
        _reset_planning()
        if record.confirmed:
            flash(tr("تم تأكيد سجلك الأكاديمي", "Your academic record is confirmed"), "success")
            return redirect(url_for("planning.courses"))
        if confirm:
            flash(tr("لم يتم التأكيد بعد. راجع الملاحظات المظللة أدناه",
                     "Not confirmed yet. Check the highlighted items below"))
        else:
            flash(tr("تم حفظ التعديلات", "Your changes are saved"), "success")
        return redirect(url_for("record.review"))

    record, general, rows = load_review(catalog)
    questions = {}
    for index, question in enumerate(record.questions):
        if question.id.startswith("row:"):
            questions.setdefault(int(question.id.split(":")[1]), []).append((index, question))
    return render_template(
        "review.html", record=record, catalog=catalog, grades=GRADES, grade_label=grade_label,
        general=general, rows=rows, row_questions=questions,
        other_questions=[(i, q) for i, q in enumerate(record.questions)
                         if not q.id.startswith("row:")],
        names={c.code: c.name for c in catalog},
        open_items=len(general) + len(set(rows) | {
            i for i, items in questions.items() if any(not q.answer for _, q in items)}
        ) + sum(not q.answer for q in record.questions if not q.id.startswith("row:")),
    )


@bp.post("/delete")
@role_required("student")
def delete():
    db.delete_my_data()
    flash(tr("حُذفت خطتك وكل ما بُني عليها", "Your plan and everything built from it is deleted"),
          "success")
    return redirect(url_for("record.upload"))


def _apply_form(record: StudentRecord, catalog) -> StudentRecord:
    """The answers and corrections from the review page."""
    known = {c.code: c for c in catalog}
    answers = {q.id: request.form.get(f"answer{i}", "").strip()[:100]
               for i, q in enumerate(record.questions)}
    asked = {int(q.id.split(":")[1]) for q in record.questions if q.id.startswith("row:")}
    # Question ids point at row numbers, so they are answered before any row is removed.
    record = apply_answers(record, answers, catalog)
    by_row = {}
    kept_questions = []
    for q in record.questions:
        if q.id.startswith("row:"):
            by_row.setdefault(int(q.id.split(":")[1]), []).append(q)
        else:
            # Unticking a box takes the answer back.
            q.answer = answers.get(q.id) or None
            kept_questions.append(q)

    courses = []
    extra = [i for i in range(len(record.courses), MAX_ROWS) if f"code{i}" in request.form]
    for i, course in [*enumerate(record.courses), *((i, None) for i in extra)]:
        if request.form.get(f"drop{i}"):
            continue
        if i in asked:
            if course.status == CourseStatus.UNCLEAR:
                for q in by_row.get(i, []):
                    q.id = f"row:{len(courses)}:{q.id.split(':')[2]}"
                    kept_questions.append(q)
            courses.append(course)
            continue
        code = normalise(request.form.get(f"code{i}", "")).strip()
        grade = request.form.get(f"grade{i}", "")
        if course and code in ("", course.code) and grade in ("", grade_label(course)):
            if course.code in known and course.status != CourseStatus.UNCLEAR:
                course.credits = known[course.code].credits  # saving accepts the catalog hours
            if request.form.get(f"keep{i}") and course.credits:
                course.outside_catalog = True
            courses.append(course)
            continue
        if not course and not code and not grade:
            continue
        code = code or (course.code if course else "")
        if course and code == course.code and code not in known and grade in GRADES:
            courses.append(course.model_copy(update=_graded(grade)))  # only the grade changed
            continue
        if code not in known or grade not in GRADES:
            raise BadFile(tr(f"الصف {i + 1}: اختر رمزًا من الفهرس وتقديرًا",
                             f"Row {i + 1}: choose a code from the catalog and a grade"))
        term = course.term if course else None
        courses.append(TakenCourse(code=code, name=known[code].name, term=term,
                                   credits=known[code].credits, **_graded(grade)))
    record.courses, record.questions = courses, kept_questions
    return record


def _graded(grade: str) -> dict:
    status = {STUDYING: CourseStatus.IN_PROGRESS, EXEMPT: CourseStatus.EXEMPT}.get(
        grade, CourseStatus.COMPLETED)
    return {"grade": grade if status == CourseStatus.COMPLETED else None, "status": status}
