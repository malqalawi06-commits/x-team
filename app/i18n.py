"""Arabic and English. Both texts sit side by side where they are used."""
from contextvars import ContextVar

language: ContextVar[str] = ContextVar("language", default="ar")  # set per request

DAYS = {
    "sun": ("الأحد", "Sunday"), "mon": ("الاثنين", "Monday"), "tue": ("الثلاثاء", "Tuesday"),
    "wed": ("الأربعاء", "Wednesday"), "thu": ("الخميس", "Thursday"),
    "fri": ("الجمعة", "Friday"), "sat": ("السبت", "Saturday"),
}

# Answers are stored in Arabic, whatever the page language is.
STUDYING = "تدرس"
EXEMPT = "معفى"
NOT_IN_PLAN = "ليست أي مادة من هذه"
ACCEPT = "راجعت الفرق وأقبل الحساب المعروض"
EXEMPT_CHECKED = "تأكدت من المواد المعفاة"
ROWS_CHECKED = "راجعت جميع الصفوف والتقديرات"
_LABELS = {
    STUDYING: "In progress", EXEMPT: "Exempt",
    NOT_IN_PLAN: "None of these: keep it as printed",
    ACCEPT: "I checked the difference and accept the calculated value",
    EXEMPT_CHECKED: "I checked the exempt courses",
    ROWS_CHECKED: "I checked every row and grade",
}


def tr(ar: str, en: str) -> str:
    return en if language.get() == "en" else ar


def day_name(day) -> str:
    return tr(*DAYS[getattr(day, "value", day)])


def label(value: str) -> str:
    return tr(value, _LABELS.get(value, value))


def clock(minutes: int) -> str:
    return f"{minutes // 60:02}:{minutes % 60:02}"


def listed(items) -> str:
    return tr("، ", ", ").join(items)


def ar_hours(n: int) -> str:
    """The Arabic plural changes with the number: 1 ساعة, 2 ساعتان, 3 ساعات, 12 ساعة."""
    return "ساعة واحدة" if n == 1 else "ساعتان" if n == 2 else (
        f"{n} ساعات" if 3 <= n <= 10 else f"{n} ساعة")


def hours_text(n: int) -> str:
    return tr(ar_hours(n), f"{n} hour" if n == 1 else f"{n} hours")
