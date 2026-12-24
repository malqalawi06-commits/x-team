from functools import lru_cache

from PIL import Image, ImageChops, ImageDraw, ImageFont


def shape(im):
    return im.crop(im.getbbox()).resize((18, 24))


@lru_cache
def templates(alphabet):
    out = []
    for font in [
        "verdana",
        "arial",
        "tahoma",
        "calibri",
        "segoeui",
        "consola",
        "trebuc",
    ]:
        try:
            face = ImageFont.truetype(font + ".ttf", 48)
        except OSError:
            continue
        for letter in alphabet:
            im = Image.new("L", (120, 100))
            ImageDraw.Draw(im).text((5, 5), letter, font=face, fill=255)
            out.append((letter, shape(im)))
    return out


def match(im, alphabet):
    crop = shape(im)
    scores = {}
    for value, template in templates(alphabet):
        score = sum(ImageChops.difference(template, crop).tobytes()) / (18 * 24 * 255)
        scores[value] = min(scores.get(value, 1), score)
    if len(scores) < 2:
        return "?", 1, 0
    first, second = sorted(scores, key=scores.get)[:2]
    return first, round(scores[first], 2), round(scores[second] - scores[first], 2)


def read_cell(page, box, alphabet):
    im = page.crop(box).point(
        lambda v: 255 if v < (127 if alphabet.isalpha() else 110) else 0
    )

    for y in range(im.height):
        if alphabet.isdigit() and im.crop((0, y, im.width, y + 1)).histogram()[255] < 3:
            im.paste(0, (0, y, im.width, y + 1))
        if im.crop((0, y, im.width, y + 1)).histogram()[255] > im.width * 0.4:
            im.paste(0, (0, y, im.width, y + 1))
    columns = [
        im.crop((x, 0, x + 1, im.height)).histogram()[255] for x in range(im.width)
    ]
    runs = []
    start = None
    for x, total in enumerate(columns + [0]):
        if total and start is None:
            start = x
        if not total and start is not None:
            if x - start >= 4 and sum(columns[start:x]) >= 5:
                glyph = im.crop((start, 0, x, im.height))
                if alphabet.isalpha() and runs:
                    _, b, _, d = glyph.getbbox()
                    runs.append(("-" if d - b < 5 else "+", 0, 1))
                else:
                    runs.append(match(glyph, alphabet))
            start = None
    return (
        "".join(item[0] for item in runs),
        max((x[1] for x in runs), default=1),
        min((x[2] for x in runs), default=0),
    )
