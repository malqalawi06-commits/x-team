from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import db
from ..files.tables import BadFile, read_catalog, read_timetable
from ..i18n import tr
from .auth import role_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/data", methods=["GET", "POST"])
@role_required("admin")
def data():
    """Upload the catalog and the timetable. A rejected file changes nothing."""
    if request.method == "POST":
        try:
            if request.files.get("catalog"):
                courses = read_catalog(request.files["catalog"].read())
                db.save_catalog(courses)
                flash(tr(f"تم قبول فهرس المواد: {len(courses)} مادة",
                         f"Course catalog accepted: {len(courses)} courses"), "success")
            elif request.files.get("timetable"):
                if not db.load_catalog():
                    raise BadFile(tr("ارفع فهرس المواد أولًا", "Upload the course catalog first"))
                sections = read_timetable(request.files["timetable"].read(), db.load_catalog())
                db.save_timetable(sections)
                flash(tr(f"تم قبول جدول الشعب: {len(sections)} شعبة",
                         f"Timetable accepted: {len(sections)} sections"), "success")
            else:
                raise BadFile(tr("اختر ملفًا أولًا", "Choose a file first"))
        except BadFile as error:
            flash(tr(f"لم يُقبل الملف، ولم يتغير شيء. {error}",
                     f"The file was rejected and nothing changed. {error}"))
        return redirect(url_for("admin.data"))
    courses, sections = db.load_catalog(), db.load_timetable()
    return render_template(
        "admin_data.html", courses=courses, sections=sections, notes=_notes(courses, sections),
        catalog_at=db.uploaded_at("catalog"),
        timetable_at=db.uploaded_at("timetable") if sections else None)


def _notes(courses, sections) -> list[str]:
    """Things in accepted files that the administrator may want to check."""
    known = {c.code: c for c in courses}
    notes = []
    linked = {code for c in courses for code in [*c.prerequisites, *c.corequisites]}
    if odd := sorted(linked - known.keys()):
        notes.append(tr(f"متطلبات غير موجودة في الفهرس: {'، '.join(odd)}",
                        f"Requirements that are not in the catalog: {', '.join(odd)}"))
    if not sections:
        return notes
    offered = {s.course_code for s in sections}
    if outside := len(offered - known.keys()):
        notes.append(tr(f"{outside} مادة في الجدول ليست في الفهرس، فلن تُقترح على الطلبة",
                        f"{outside} courses in the timetable are not in the catalog, so they "
                        "are never suggested"))
    if missing := len(known.keys() - offered):
        notes.append(tr(f"{missing} مادة في الفهرس غير مطروحة هذا الفصل",
                        f"{missing} catalog courses are not offered this semester"))
    different = sorted({s.course_code for s in sections
                        if s.course_code in known and s.credits != known[s.course_code].credits})
    if different:
        notes.append(tr(f"ساعات مختلفة بين الملفين: {'، '.join(different)}",
                        f"Credit hours differ between the files: {', '.join(different)}"))
    return notes
