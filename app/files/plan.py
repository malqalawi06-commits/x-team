from ..models import Course, StudentRecord


def read_plan(data: bytes, filename: str, catalog: list[Course]) -> StudentRecord:
    """Read a PDF or an image. Anything unclear becomes a Question.

    Use PyMuPDF for PDFs with text. Before an image goes to ai.client, cut out
    the header: the student's name and number are printed there.
    """
    raise NotImplementedError("read_plan")


def calculate_totals(record: StudentRecord) -> StudentRecord:
    """Fill gpa and completed_hours. For repeats, see article 12 of the guide."""
    raise NotImplementedError("calculate_totals")
