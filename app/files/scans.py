"""Local Windows OCR for the standard portrait transcript. Never upload images."""

import asyncio
import io
import re

from ..i18n import tr
from ..models import StudentRecord, TakenCourse
from .plan import GRADES, check_rows_question
from .tables import BadFile


async def recognize(image):
    from winrt.windows.globalization import Language
    from winrt.windows.graphics.imaging import BitmapDecoder
    from winrt.windows.media.ocr import OcrEngine
    from winrt.windows.storage.streams import DataWriter, InMemoryRandomAccessStream

    engine = OcrEngine.try_create_from_language(Language("en-US"))
    if not engine:
        raise BadFile(tr("قراءة الصور غير متاحة على هذا الجهاز. ارفع ملف PDF أو أدخل موادك يدويًا",
                         "Images cannot be read on this server. Upload a PDF or enter your "
                         "courses by hand"))
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    stream = InMemoryRandomAccessStream()
    writer = DataWriter(stream)
    writer.write_bytes(buf.getvalue())
    await writer.store_async()
    writer.detach_stream()
    stream.seek(0)
    decoder = await BitmapDecoder.create_async(stream)
    bitmap = await decoder.get_software_bitmap_async()
    result = await engine.recognize_async(bitmap)
    return [
        (round(w.bounding_rect.x / 2), round(w.bounding_rect.y / 2), w.text)
        for line in result.lines
        for w in line.words
    ]


def scan(data, catalog):
    from PIL import Image

    from .glyphs import read_cell

    with Image.open(io.BytesIO(data), formats=["PNG", "JPEG"]) as im:
        if im.width * im.height > 12_000_000 or not 0.68 < im.width / im.height < 0.74:
            raise BadFile(tr(
                "شكل هذه الصورة لا يطابق كشف المواد. صوّر الصفحة كاملة، أو أدخل موادك يدويًا",
                "This image does not look like a transcript page. Capture the whole page, or "
                "enter your courses by hand"))
        page = im.convert("L").resize((1254, 1764))
    # Only the code, grade and term columns below the header are processed.

    # Read two contrasts. Missing or conflicting values stay unresolved.
    words = []
    for contrast, shift in [(105, 55), (140, 0)]:
        clean = Image.new("L", (520, 1260), 255)
        for x, start, end in [
            (16, 114, 310),
            (200 + shift, 905, 993),
            (280 + shift, 1030, 1160),
        ]:
            clean.paste(page.crop((start, 350, end, 1610)), (x, 0))
        clean = clean.point(lambda v, level=contrast: 255 if v > level else 0)
        if not shift:
            for y in range(clean.height):
                if clean.crop((0, y, 520, y + 1)).histogram()[0] > 115:
                    clean.paste(255, (0, y, 520, y + 1))
        for x, y, text in asyncio.run(recognize(clean.resize((1040, 2520)))):
            words.append((x - shift if x > 190 else x, y, text.upper()))
    years = [y for x, y, text in words if x > 270 and re.fullmatch(r"20\d\d-\d", text)]
    if not years or min(years) > 28:
        raise BadFile(tr("لم نتمكن من تمييز صفوف المواد في الصورة. جرّب صورة أوضح أو ملف PDF",
                         "We could not find the course rows in this image. Try a clearer image "
                         "or a PDF"))
    lookup = {c.code: c for c in catalog}
    record = StudentRecord(
        courses=[],
        questions=[check_rows_question("scan")],
    )
    for center in range(10, max(years) + 18, 35):
        row = [(x, w) for x, y, w in words if abs(center - y) < 15]
        codes = {w for x, w in row if x < 160 and w in lookup}
        grades = {w for x, w in row if 200 <= x < 270 and w in GRADES}
        terms = {w for x, w in row if x >= 270 and re.fullmatch(r"20\d\d-\d", w)}
        # Cross-check isolated glyphs that Windows OCR often drops (single letters and minus signs).
        y = 370 + round(34.8 * len(record.courses))
        if not codes:
            code, score, margin = read_cell(
                page, (120, y - 14, 307, y + 14), "0123456789"
            )
            if code in lookup and score < 0.24 and margin >= 0.04:
                codes.add(code)
        mark, score, margin = read_cell(page, (910, y - 12, 988, y + 14), "ABCDFWIP")
        if mark in GRADES and score < 0.22 and margin >= 0.06:
            if len(mark) == 2 and mark[0] in grades:
                grades.remove(mark[0])
            grades.add(mark)
        subject = lookup[codes.pop()] if len(codes) == 1 else None
        grade = grades.pop() if len(grades) == 1 else None
        record.courses.append(
            TakenCourse(
                code=subject.code if subject else "",
                name=subject.name if subject else "",
                credits=subject.credits if subject else 0,
                grade=grade,
                term=terms.pop() if len(terms) == 1 else None,
                status="completed" if grade and subject else "unclear",
            )
        )
    return record
