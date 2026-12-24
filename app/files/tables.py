from ..models import Course, Section


class BadFile(ValueError):
    """The file is wrong. The message is shown to the user, so keep it clear."""


def read_catalog(data: bytes) -> list[Course]:
    """Raise BadFile if this is not a catalog, such as a timetable."""
    raise NotImplementedError("read_catalog")


def read_timetable(data: bytes, catalog: list[Course]) -> list[Section]:
    """Raise BadFile if this is not a timetable, such as a catalog."""
    raise NotImplementedError("read_timetable")
