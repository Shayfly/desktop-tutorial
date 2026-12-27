"""The sheet of interface parts that the tests of the frames use: made here with PIL, the shape Google is asked for. It is a test picture: no game and no shared set carries it."""
import io

from PIL import Image, ImageDraw

GREEN = (0, 255, 0)


def sheet_png(size=1024, *, change=None, closed=True) -> bytes:
    """Four parts on flat green, in the order of game_parts.PARTS. `change(draw, half)` paints over the sheet; closed=False cuts a gap in the rim of the bar."""
    k = 4 * size / 1024
    im = Image.new('RGB', (4 * size, 4 * size), GREEN)
    d = ImageDraw.Draw(im)
    box = lambda x0, y0, x1, y1: tuple(round(v * k) for v in (x0, y0, x1, y1))
    d.ellipse(box(116, 116, 396, 396), fill=(150, 90, 20))
    d.ellipse(box(136, 136, 376, 376), fill=(240, 180, 60))
    d.rounded_rectangle(box(572, 186, 964, 326), round(60 * k), fill=(150, 90, 20))
    d.rounded_rectangle(box(588, 202, 948, 310), round(46 * k), fill=(240, 180, 60))
    for x0, y0, x1, y1, r, rim in ((76, 636, 436, 876, 48, 26), (560, 720, 976, 816, 48, 20)):
        d.rounded_rectangle(box(x0, y0, x1, y1), round(r * k), fill=(110, 60, 20))
        d.rounded_rectangle(box(x0 + 6, y0 + 6, x1 - 6, y1 - 6), round((r - 6) * k), fill=(245, 190, 70))
        d.rounded_rectangle(box(x0 + rim, y0 + rim, x1 - rim, y1 - rim), round((r - rim) * k), fill=GREEN)
    if not closed:
        d.rectangle(box(760, 700, 790, 760), fill=GREEN)
    if change:
        change(d, lambda *a: box(*a))
    im = im.resize((size, size), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, format='PNG')
    return out.getvalue()
