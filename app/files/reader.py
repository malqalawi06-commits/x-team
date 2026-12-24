"""One way in for every uploaded plan: PDF, two-column report, scan or photo.

Everything is read on this computer. No plan is ever sent to an AI model, because
the student's name and number are printed on it.
"""
import re
import unicodedata

from ..i18n import tr
from ..models import Course, StudentRecord
from .plan import read_plan
from .report import read_report
from .tables import BadFile


def read_upload(data: bytes, filename: str, catalog: list[Course]) -> StudentRecord:
    """Raises BadFile, with a message for the student, if the plan cannot be read."""
    record = _read(data, filename, catalog)
    record.major = record.major or _find_major(data)
    return record


def _find_major(data: bytes) -> str:
    """The major printed on a PDF, or "" if it is not clear. The student checks it.

    The name is printed near it, so only the words right next to the label are taken.
    """
    import pymupdf

    if not data.startswith(b"%PDF"):
        return ""
    label = "التخصص"
    with pymupdf.open(stream=data, filetype="pdf") as document:
        text = unicodedata.normalize("NFKC", document[0].get_text())
    lines = [" ".join(line.split()) for line in text.splitlines()]
    for i, line in enumerate(lines):
        if label not in line:
            continue
        before, after = line.split(label, 1)
        after_words = re.match(r"\s*:\s*([^\d:]+)$", after)
        if before.strip().endswith(":") and not after.strip(": ") and before.count(":") > 1:
            found = lines[i + 1] if i + 1 < len(lines) else ""  # the value is on the next line
        else:
            found = after_words[1] if after_words else before.strip(" :")
        found = found.strip()
        if re.fullmatch(r"[^\W\d_][^\d:]{2,59}", found):
            return found
    return ""


def _read(data: bytes, filename: str, catalog: list[Course]) -> StudentRecord:
    if record := read_report(data, catalog):
        return record
    try:
        return read_plan(data, filename, catalog)
    except NotImplementedError:  # an image, or a PDF that holds only an image
        return _read_image(render_scan(data) if data.startswith(b"%PDF") else data, catalog)


def _read_image(data: bytes, catalog: list[Course]) -> StudentRecord:
    try:
        from .scans import scan

        return scan(data, catalog)
    except (ImportError, OSError, ValueError) as error:
        if isinstance(error, BadFile):
            raise
        raise BadFile(tr(
            "تعذرت قراءة الصورة. ارفع الخطة كملف PDF، أو أدخل موادك يدويًا في الأسفل",
            "The image could not be read. Upload the plan as a PDF, or enter your courses "
            "by hand below")) from error


def render_scan(data):
    """Rasterize just one portrait transcript at the OCR adapter's input size."""
    import pymupdf

    with pymupdf.open(stream=data, filetype="pdf") as document:
        if len(document) != 1:
            raise BadFile(tr(
                "الملف المصور يجب أن يكون صفحة واحدة. يمكنك أيضًا إدخال موادك يدويًا",
                "A scanned plan must be one page. You can also enter your courses by hand"))
        page = document[0]
        if not page.rect.height or not 0.68 < page.rect.width / page.rect.height < 0.74:
            raise BadFile(tr(
                "شكل هذه الصورة لا يطابق كشف المواد. صوّر الصفحة كاملة، أو أدخل موادك يدويًا",
                "This image does not look like a transcript page. Capture the whole page, or "
                "enter your courses by hand"))
        scale = 1764 / page.rect.height
        pix = page.get_pixmap(
            matrix=pymupdf.Matrix(scale, scale), colorspace=pymupdf.csGRAY
        )
        return pix.tobytes("png")
