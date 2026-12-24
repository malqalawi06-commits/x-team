from flask import Blueprint, flash, redirect, render_template, request, url_for

from .. import db
from ..files.tables import BadFile, read_catalog, read_timetable
from .auth import role_required

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/data", methods=["GET", "POST"])
@role_required("admin")
def data():
    """Journey 1: upload the catalog and the timetable."""
    if request.method == "POST":
        try:
            if "catalog" in request.files:
                db.save_catalog(read_catalog(request.files["catalog"].read()))
            elif "timetable" in request.files:
                if not db.load_catalog():
                    raise BadFile("ارفع فهرس المواد أولًا")
                sections = read_timetable(
                    request.files["timetable"].read(), db.load_catalog()
                )
                db.save_timetable(sections)
            else:
                raise BadFile("اختر ملفا أولا")
            flash("تم رفع الملف")
        except BadFile as error:
            flash(str(error))
        return redirect(url_for("admin.data"))
    return render_template(
        "admin_data.html", courses=db.load_catalog(), sections=db.load_timetable()
    )
