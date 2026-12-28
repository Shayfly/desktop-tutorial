"""Shared fixtures of the own-picture tests: pages in the section library's markup for several kinds of business (the
platform reads places from any site's own headings and lists; nothing in the code knows these businesses), and real image
bytes."""
from __future__ import annotations

import io

from PIL import Image


def png(colour=(200, 80, 40), size=(900, 700)) -> bytes:
    out = io.BytesIO()
    Image.new('RGB', size, colour).save(out, format='PNG')
    return out.getvalue()


def jpeg_with_exif() -> bytes:
    im = Image.new('RGB', (900, 700), (10, 90, 160))
    exif = Image.Exif()
    exif[0x010F] = 'SecretCamera'
    exif[0x9286] = 'gps-like-private-note'
    out = io.BytesIO()
    im.save(out, format='JPEG', exif=exif.tobytes())
    return out.getvalue()


def rows(names):
    return ''.join(f'<li><div class="item-head"><h4>{n}</h4><span>48 ₪</span></div><p>{n} בבית.</p></li>' for n in names)


def cards(names):
    return ''.join(f'<article class="card"><h3>{n}</h3><p>פרטים נוספים.</p></article>' for n in names)


def site(title: str, sections: list[tuple[str, str, str]]) -> str:
    """(id, heading, inner html) per section, with a menu in the header, as the library writes it."""
    nav = ''.join(f'<a href="#{i}">{h}</a>' for i, h, _ in sections)
    body = ''.join(f'<section id="{i}"><div class="wrap"><h2>{h}</h2>{inner}</div></section>\n' for i, h, inner in sections)
    return (f'<!doctype html>\n<html lang="he" dir="rtl"><head><meta charset="utf-8"><title>{title}</title></head>\n'
            f'<body><header><nav>{nav}</nav></header>\n<main><h1>{title}</h1>\n{body}</main>\n'
            '<footer><p>כל הזכויות שמורות</p></footer></body></html>\n')


def items(names):
    return f'<ul class="items">{rows(names)}</ul>'


def grid(names):
    return f'<div class="grid">{cards(names)}</div>'


RESTAURANT = site('טרטוריה', [('menu', 'תפריט', '<h3>פסטות</h3>' + items(['ספגטי אליו אוליו', 'ספגטי בולונז', 'לזניה'])
                               + '<h3>קינוחים</h3>' + items(['טירמיסו'])), ('about', 'הסיפור שלנו', '<p>מאז 1998.</p>')])
ELECTRIC = site('חשמל העיר', [('cat', 'המחלקות', grid(['מסכים וטלוויזיות', 'מערכות סטריאו לבית', 'מכונות כביסה', 'מקררים']))])
BLOG = site('יומן מסע', [('tw', 'טייוואן', '<p>שבוע ראשון.</p>'), ('ad', 'אבו דאבי', '<p>שלושה ימים.</p>')])
LAWYER = site('משרד עורכי דין', [('team', 'הצוות', grid(['עו״ד דנה לוי', 'עו״ד יוסף חורי', 'עו״ד אמיר כהן'])),
                                ('areas', 'תחומי עיסוק', grid(['דיני עבודה', 'דיני משפחה']))])
CONTRACTOR = site('בונים טוב', [('projects', 'פרויקטים', grid(['מגדל הזית', 'שכונת הפרחים', 'בית ספר אורט']))])
CLINIC = site('מרפאות שן', [('branches', 'סניפים', grid(['חיפה', 'באר שבע', 'תל אביב']))])
BEEKEEPER = site('The Falconry School', [('birds', 'Our birds', grid(['Barn owl', 'Peregrine falcon', 'Harris hawk'])),
                                         ('walks', 'Hawk walks', '<p>Saturdays.</p>')])
BAKERY_AR = site('مخبز الحي', [('bread', 'الخبز', grid(['خبز الطابون', 'كعك بالسمسم']))])

SITES = {'restaurant': RESTAURANT, 'electric': ELECTRIC, 'blog': BLOG, 'lawyer': LAWYER, 'contractor': CONTRACTOR,
         'clinic': CLINIC, 'falconry': BEEKEEPER, 'bakery': BAKERY_AR}


def repo(page: str) -> dict:
    return {'public/index.html': page, 'public/styles.css': 'body{margin:0}\n', 'server.py': 'print(1)\n'}


def attachment(n: int, data: bytes, mime: str = 'image/png') -> dict:
    import hashlib
    return {'id': 'att_' + f'{n:032x}', 'kind': 'image', 'mime': mime, 'size_bytes': len(data),
            'sha256': hashlib.sha256(data).hexdigest(), 'width': 900, 'height': 700}
