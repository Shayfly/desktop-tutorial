"""The 30 domains as data the platform reads (warehouse 127, the owner 2026-11-22).

A domain file (`docs/domains/<slug>.md`) is written for people. This module turns each one into a record the engine
can use: the mandatory facts (each with the one question to ask the customer and the human reason), the verified
references, and whether the legal and site-vs-app sections say anything. The records are generated, never written by
hand (AGENTS.md rule 3), and the committed file must equal what the generator produces:

    python -m omni_prod.domain_registry --write      # regenerate omni_prod/domain_registry.json
    python -m omni_prod.domain_registry --check      # exit 1 on drift or on a domain that breaks the schema

A domain that breaks the schema fails loudly, naming the domain and the field. Nothing is filled in.

Site profile (the site-level plan, section 7 layer A, 2026-12-04): a domain file may end with `## 12. Site profile`, and
the 8 sectors that have no domain file yet (the 7 engine categories with no domain, plus ice-cream shops) carry only
that section, in `docs/domains/profiles/<slug>.md`. A profile says what an excellent site in the sector contains:
`typical_sections` (ordered; level must or premium), `objects` (the records the site lists, with typed fields) and
`questions` (what intake may ask, each naming the field or section it fills). A profile is the author's draft: the
registry marks it `verified: false`, and a source column names where a question came from (a search snippet of
2026-12-04 whose URL was not kept, or the author's knowledge; neither cites a source). An unknown key, level, type, heading or a malformed row fails loudly.
"""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / 'docs' / 'domains'
DATA = Path(__file__).with_name('domain_registry.json')

HEADINGS = ('1. Objects', '2. Rules', '3. Mandatory facts', '4. Declared defaults', '5. Failure modes',
            '6. Professional language', '7. Legal', '8. Site vs app', '9. References', '10. Skeletons',
            '11. Not verified')
PROFILE_HEADING = '12. Site profile'            # optional in a domain file (parse), required by build()
MIN_REFERENCES, MAX_REFERENCES = 5, 8           # docs/domains/README.md, reference rules 1 and 10

# The engine's business categories (vertical_palettes.json) and the domain file each one reads. None: no domain file
# yet -- said out loud in the build evidence (domain_for returns None and the caller records it), never a neighbour.
CATEGORY_DOMAIN = {
    'accountants': 'accountant', 'aesthetics': 'beauty-cosmetics', 'alcohol': None, 'bakeries': 'cafe-bakery',
    'butcher': 'butcher-deli', 'cabins': 'hotel-guesthouse', 'cafes': 'cafe-bakery', 'catering': None,
    'clinics_physio': 'clinic', 'cosmetics': 'beauty-cosmetics', 'delis': 'butcher-deli', 'dental': 'dentist',
    'design_branding': 'portfolio', 'digital_marketing': None, 'electrical': 'craftsman-renovation',
    'fashion': 'clothing-shop', 'furniture_interior': None, 'gyms': 'fitness-trainer', 'hair_salons': 'hair-salon',
    'hvac': 'craftsman-renovation', 'jewelry': None, 'lawyers': 'lawyer', 'locksmiths': 'craftsman-renovation',
    'moving': None, 'nails': 'beauty-cosmetics', 'personal_training': 'fitness-trainer',
    'photographers': 'photographer', 'plumbing': 'craftsman-renovation', 'realty': 'real-estate-agent',
    'renovation': 'craftsman-renovation', 'restaurants': 'restaurant', 'vets': None,
}
# The categories with no domain file read a profile-only file (docs/domains/profiles/<slug>.md) instead.
CATEGORY_PROFILE_ONLY = {
    'alcohol': 'alcohol-shop', 'catering': 'catering', 'digital_marketing': 'digital-marketing',
    'furniture_interior': 'furniture-interior', 'jewelry': 'jewelry', 'moving': 'moving', 'vets': 'vet-clinic',
}
# Profile-only files no engine category reaches yet. Ice-cream shops: vertical_palettes.json has no such category and
# `cafes`/`bakeries` read cafe-bakery.md, which is about coffee and bread. Adding the category is a separate change.
PROFILE_WITHOUT_CATEGORY = ('gelato-shop',)


class DomainError(ValueError):
    """A domain file breaks the schema. The message names the domain and the field."""


_SECTION = re.compile(r'^## (\d+\. .+?)\s*$', re.M)
_ROW = re.compile(r'^\|(.+)\|\s*$')
_URL = re.compile(r'https?://[^\s|)]+')


def _sections(text: str, where: str = 'the text') -> dict[str, str]:
    """Heading -> body. A heading that appears twice fails naming the section and the file (`where`): the dict used to
    keep the last body and drop the first without a word."""
    marks = list(_SECTION.finditer(text))
    out: dict[str, str] = {}
    for i, m in enumerate(marks):
        if m.group(1) in out:
            raise DomainError(f'{where}: section "{m.group(1)}" appears twice')
        out[m.group(1)] = text[m.end():(marks[i + 1].start() if i + 1 < len(marks) else len(text))]
    return out


def _cells(line: str) -> list[str]:
    return [c.strip() for c in _ROW.match(line).group(1).split('|')]


def _facts(body: str, slug: str) -> list[dict]:
    """Every numbered row of every table in section 3. The first table is always needed; a later table is needed only
    under the condition written in the line above it ("Needed only when the product takes online bookings:")."""
    out, condition, tables, last_text, in_table = [], None, 0, '', False
    for line in body.splitlines():
        if _ROW.match(line):
            if not in_table:
                in_table, tables = True, tables + 1
                condition = None if tables == 1 else (last_text.rstrip(':').strip() or None)
            cells = _cells(line)
            if not cells or not re.fullmatch(r'\d+', cells[0]):
                continue                                     # header or separator row
            if len(cells) < 4 or not all(cells[1:4]):
                raise DomainError(f'{slug}: mandatory fact {cells[0]} must have a fact, a question and a reason')
            out.append({'n': int(cells[0]), 'fact': cells[1], 'question': cells[2].strip('"“”'),
                        'why': cells[3], 'when': condition})
        else:
            in_table = False
            if line.strip():
                last_text = line.strip()
    return out


def _references(body: str) -> list[str]:
    urls = []
    for line in body.splitlines():
        if _ROW.match(line):
            cells = _cells(line)
            if cells and re.fullmatch(r'\d+', cells[0]) and len(cells) > 1:
                m = _URL.search(cells[1])
                if m:
                    urls.append(m.group(0).rstrip('.,'))
    return urls


def _terms(body: str, slug: str) -> list[dict]:
    """Section 6: the trade's words. `he_verified` is False when the author marked the Hebrew "not verified" (or left
    it empty): such a word is never handed to a model as the trade's word."""
    out, header = [], None
    for line in body.splitlines():
        if not _ROW.match(line):
            continue
        cells = _cells(line)
        if header is None:
            header = [c.lower() for c in cells]
            if header[:4] != ['english', 'meaning', 'hebrew', 'arabic']:
                raise DomainError(f'{slug}: section "6. Professional language" table must be English | Meaning | '
                                  f'Hebrew | Arabic; found {cells}')
            continue
        if set(''.join(cells)) <= set('-: '):
            continue                                         # the separator row
        en, meaning, he, ar = (cells + ['', '', '', ''])[:4]
        verified = bool(he) and 'not verified' not in he.lower()
        out.append({'en': en, 'meaning': meaning, 'he': he, 'ar': ar, 'he_verified': verified})
    if not out:
        raise DomainError(f'{slug}: section "6. Professional language" has no terms')
    return out


# Section 7's subsections. The first two are required in every file: what applies almost everywhere, and Israel (the
# jurisdiction of a Hebrew page, JURISDICTION_BY_SCRIPT). The last is a note to the platform, never shown to a customer.
LEGAL_EVERYWHERE, LEGAL_ISRAEL, LEGAL_PLATFORM = 'Applies almost everywhere', 'Israel', 'What the product does with this'


def _legal(body: str, slug: str) -> dict:
    """Section 7 as the page's questions for a lawyer: every `### group` with its bullets (bold marks removed, the text
    otherwise as written -- "not verified" stays), and the platform's own rules apart. A file without the two required
    groups, or with an empty one, fails naming the domain and the group; nothing is filled in."""
    groups, current = {}, None
    for line in body.splitlines():
        if line.startswith('### '):
            current = line[4:].strip()
            if current in groups:
                raise DomainError(f'{slug}: legal group {current!r} appears twice')
            groups[current] = []
        elif current is not None and re.match(r'[-*] ', line):
            item = ' '.join(line[2:].replace('**', '').split())
            if item:
                groups[current].append(item)
    for needed in (LEGAL_EVERYWHERE, LEGAL_ISRAEL):
        if not groups.get(needed):
            raise DomainError(f'{slug}: legal group {needed!r} is missing or has no items')
    rules = groups.pop(LEGAL_PLATFORM, [])
    return {'groups': [{'heading': h, 'items': items} for h, items in groups.items() if items], 'platform_rules': rules}


# ---- site profile (section 12) -------------------------------------------------------------------------------------
LEVELS = ('must', 'premium')
# Where a profile question came from. `snippet-no-url`: a search snippet of 2026-12-04 (no site opened) whose URL was not
# kept, so it cannot be checked. `author`: the author's own knowledge. Neither cites a source; a question gets a cited
# source only when its URL and date are committed. The old label `research-2026-12-04` is refused.
SOURCES = ('snippet-no-url', 'author')
# The business facts a typical section may depend on (the optional `when` column of `### Typical sections`). A section
# with a `when` applies only when the business answers yes to it; one without applies to every business of the sector.
CONDITIONS = ('kosher', 'seated_service')
SCALAR_TYPES = ('text', 'longtext', 'number', 'money', 'price_map', 'bool', 'list', 'hours_week', 'url', 'phone',
                'email', 'image', 'date')
_NAME = re.compile(r'[a-z][a-z0-9_]*')
_SUBHEAD = re.compile(r'^(#{3,4}) (.+?)\s*$')
PROFILE_PARTS = ('Typical sections', 'Objects', 'Questions')
_HEADERS = {'Typical sections': (['#', 'section', 'level', 'why'], ['#', 'section', 'level', 'why', 'when']),
            'Objects': (['field', 'type', 'required', 'note'],), 'Questions': (['#', 'question', 'fills', 'source'],)}
_SEPARATOR_CELL = re.compile(r':?-{3,}:?')


def _check_type(t: str, where: str) -> None:
    if t in SCALAR_TYPES or (t.startswith('ref:') and _NAME.fullmatch(t[4:])):
        return
    if t.startswith('enum:'):
        vals = t[5:].split('/')
        if len(vals) >= 2 and all(re.fullmatch(r'[a-z0-9_]+', v) for v in vals) and len(set(vals)) == len(vals):
            return
    raise DomainError(f'{where}: unknown field type {t!r}; allowed {list(SCALAR_TYPES)}, ref:<object>, enum:a/b')


def _profile(body: str, slug: str) -> dict:
    """Section 12 -> {typical_sections, objects, questions, verified: False}. Prose above the first `###` is ignored;
    inside a part only its table (and, in Objects, one `#### <object>` line before each table) is allowed."""
    where = f'{slug} (section "{PROFILE_HEADING}")'
    parts: dict[str, list[str]] = {}
    current = None
    for line in body.splitlines():
        m = _SUBHEAD.match(line)
        if m and m.group(1) == '###':
            current = m.group(2)
            if current not in PROFILE_PARTS:
                raise DomainError(f'{where}: unknown part {current!r}; allowed {list(PROFILE_PARTS)}')
            if current in parts:
                raise DomainError(f'{where}: part {current!r} appears twice')
            parts[current] = []
        elif current is not None:
            parts[current].append(line)
    if tuple(parts) != PROFILE_PARTS:
        raise DomainError(f'{where}: parts must be exactly {list(PROFILE_PARTS)} in order; found {list(parts)}')

    def rows(part: str, lines: list[str]) -> list[list[str]]:
        """The data rows of one table; the header must match; anything else but blank lines fails. Exactly one separator
        row (cells like `---`, `:--`) follows the header; an empty row or a row of dashes elsewhere fails."""
        out, header, separated = [], None, False
        for line in lines:
            if not line.strip():
                continue
            if not _ROW.match(line):
                raise DomainError(f'{where}: part {part!r} has a line that is not a table row: {line.strip()[:60]!r}')
            cells = _cells(line)
            if header is None:
                header = [c.lower() for c in cells]
                if header not in _HEADERS[part]:
                    raise DomainError(f'{where}: part {part!r} table header must be one of {list(_HEADERS[part])}; '
                                      f'found {header}')
                continue
            if not separated:
                if len(cells) != len(header) or not all(_SEPARATOR_CELL.fullmatch(c) for c in cells):
                    raise DomainError(f'{where}: part {part!r} needs a separator row (---) right after the header; '
                                      f'found {cells[:2]}')
                separated = True
                continue
            if set(''.join(cells)) <= set('-: '):
                raise DomainError(f'{where}: part {part!r} has an empty or dash-only row')
            if len(cells) != len(header):
                raise DomainError(f'{where}: part {part!r} row has {len(cells)} cells, needs {len(header)}: '
                                  f'{cells[:2]}')
            out.append(cells)
        if header is None:
            raise DomainError(f'{where}: part {part!r} has no table')
        return out

    sections, seen = [], set()
    for i, (n, name, level, why, *rest) in enumerate(rows('Typical sections', parts['Typical sections']), 1):
        if n != str(i):
            raise DomainError(f'{where}: typical section numbers must be 1, 2, 3 ... in order; row {i} says {n!r}')
        if not name or not why:
            raise DomainError(f'{where}: typical section {i} needs a name and a reason')
        if level not in LEVELS:
            raise DomainError(f'{where}: typical section {name!r} has level {level!r}; allowed {list(LEVELS)}')
        if name.lower() in seen:
            raise DomainError(f'{where}: typical section {name!r} appears twice')
        seen.add(name.lower())
        when = rest[0] if rest and rest[0] else None
        if when is not None and when not in CONDITIONS:
            raise DomainError(f'{where}: typical section {name!r} has condition {when!r}; allowed {list(CONDITIONS)}')
        sections.append({'n': i, 'name': name, 'level': level, 'why': why, 'when': when})
    if not any(x['level'] == 'must' for x in sections):
        raise DomainError(f'{where}: no typical section is a must')

    objects, blocks, obj = [], [], None
    for line in parts['Objects']:
        m = _SUBHEAD.match(line)
        if m and m.group(1) == '####':
            if not _NAME.fullmatch(m.group(2)):
                raise DomainError(f'{where}: object name {m.group(2)!r} must be lower_snake_case')
            obj = (m.group(2), [])
            blocks.append(obj)
        elif obj is None:
            if line.strip():
                raise DomainError(f'{where}: part \'Objects\' must start with "#### <object>"')
        else:
            obj[1].append(line)
    if not blocks:
        raise DomainError(f'{where}: no objects')
    names = [b[0] for b in blocks]
    if len(set(names)) != len(names):
        raise DomainError(f'{where}: an object is listed twice')
    for oname, lines in blocks:
        fields, fnames = [], set()
        for field, ftype, required, note in rows('Objects', lines):
            if not _NAME.fullmatch(field):
                raise DomainError(f'{where}: object {oname!r} field {field!r} must be lower_snake_case')
            if field in fnames:
                raise DomainError(f'{where}: object {oname!r} field {field!r} appears twice')
            fnames.add(field)
            _check_type(ftype, f'{where}: object {oname!r} field {field!r}')
            if ftype.startswith('ref:') and ftype[4:] not in names:
                raise DomainError(f'{where}: object {oname!r} field {field!r} refers to unknown object {ftype[4:]!r}')
            if required not in ('yes', 'no'):
                raise DomainError(f'{where}: object {oname!r} field {field!r} required must be yes or no')
            fields.append({'name': field, 'type': ftype, 'required': required == 'yes', 'note': note})
        if not fields:
            raise DomainError(f'{where}: object {oname!r} has no fields')
        objects.append({'name': oname, 'fields': fields})

    valid = {f'{o["name"]}.{f["name"]}' for o in objects for f in o['fields']}
    valid |= {f'section:{x["name"]}' for x in sections}
    questions = []
    for i, (n, question, fills, source) in enumerate(rows('Questions', parts['Questions']), 1):
        if n != str(i):
            raise DomainError(f'{where}: question numbers must be 1, 2, 3 ... in order; row {i} says {n!r}')
        if not question.strip('"“” '):
            raise DomainError(f'{where}: question {i} is empty')
        if fills not in valid:
            raise DomainError(f'{where}: question {i} fills {fills!r}, which is no declared object.field or '
                              f'section:<name>')
        if source not in SOURCES:
            raise DomainError(f'{where}: question {i} source {source!r}; allowed {list(SOURCES)}')
        questions.append({'n': i, 'question': question.strip('"“”'), 'fills': fills, 'source': source})
    if not questions:
        raise DomainError(f'{where}: no questions')
    return {'verified': False, 'typical_sections': sections, 'objects': objects, 'questions': questions}


def parse_profile_only(text: str, slug: str) -> dict:
    """A profile-only file: `# <name>`, optional prose, then exactly one section, `## 12. Site profile`."""
    first = text.splitlines()[0] if text.strip() else ''
    if not first.startswith('# ') or not first[2:].strip():
        raise DomainError(f'{slug}: the first line must be "# <name>"')
    sections = _sections(text, f'{slug}.md')
    if tuple(sections) != (PROFILE_HEADING,):
        raise DomainError(f'{slug}: a profile-only file has exactly one section, "{PROFILE_HEADING}"; '
                          f'found {list(sections)}')
    return {'slug': slug, 'name': first[2:].strip(), 'profile': _profile(sections[PROFILE_HEADING], slug)}


def parse(text: str, slug: str) -> dict:
    """One domain file -> one record. Raises DomainError naming the domain and the field."""
    first = text.splitlines()[0] if text.strip() else ''
    if not first.startswith('# ') or not first[2:].strip():
        raise DomainError(f'{slug}: the first line must be "# <domain name>"')
    sections = _sections(text, f'{slug}.md')
    heads = tuple(sections)
    profile_body = sections.get(PROFILE_HEADING)
    if heads not in (HEADINGS, HEADINGS + (PROFILE_HEADING,)):
        missing = [h for h in HEADINGS if h not in sections]
        raise DomainError(f'{slug}: headings must be exactly {list(HEADINGS)} in order; '
                          + (f'missing {missing}' if missing else f'found {list(sections)}'))
    for h in ('7. Legal', '8. Site vs app'):
        if not sections[h].strip():
            raise DomainError(f'{slug}: section "{h}" is empty')
    facts = _facts(sections['3. Mandatory facts'], slug)
    if not facts:
        raise DomainError(f'{slug}: no mandatory facts')
    if not any(f['when'] is None for f in facts):
        raise DomainError(f'{slug}: no mandatory fact is needed always')
    refs = _references(sections['9. References'])
    if not MIN_REFERENCES <= len(refs) <= MAX_REFERENCES:
        raise DomainError(f'{slug}: {len(refs)} references; {MIN_REFERENCES} to {MAX_REFERENCES} are required')
    if len(set(refs)) != len(refs):
        raise DomainError(f'{slug}: a reference is listed twice')
    terms = _terms(sections['6. Professional language'], slug)
    legal = _legal(sections['7. Legal'], slug)
    record = {'slug': slug, 'name': first[2:].strip(), 'mandatory_facts': facts, 'references': refs, 'terms': terms,
              'legal': legal}
    if profile_body is not None:
        record['profile'] = _profile(profile_body, slug)
    return record


def build(docs: Path | None = None, profiles: Path | None = None) -> dict:
    docs = DOCS if docs is None else docs          # read at call time, so a test (or a caller) can point DOCS elsewhere
    files = sorted(p for p in docs.glob('*.md') if p.name != 'README.md')
    if not files:
        raise DomainError(f'no domain files in {docs}')
    domains = {p.stem: parse(p.read_text(encoding='utf-8'), p.stem) for p in files}
    for category, slug in CATEGORY_DOMAIN.items():
        if slug is not None and slug not in domains:
            raise DomainError(f'category {category} points at domain {slug}, which has no file')
    for slug, d in domains.items():
        if 'profile' not in d:
            raise DomainError(f'{slug}: no section "{PROFILE_HEADING}" (typical sections, objects, questions)')
    pdir = docs / 'profiles' if profiles is None else profiles
    only = {p.stem: parse_profile_only(p.read_text(encoding='utf-8'), p.stem)
            for p in sorted(pdir.glob('*.md'))} if pdir.is_dir() else {}
    clash = sorted(set(only) & set(domains))
    if clash:
        raise DomainError(f'profile-only file(s) {clash} share a slug with a domain file')
    reachable = {}
    for category, slug in CATEGORY_DOMAIN.items():
        if slug is None:
            slug = CATEGORY_PROFILE_ONLY.get(category)
            if slug is None:
                raise DomainError(f'category {category} has neither a domain file nor a profile-only file')
            if slug not in only:
                raise DomainError(f'category {category} points at profile {slug}, which is missing from {pdir}')
        reachable[category] = slug
    for slug in only:
        if slug not in reachable.values() and slug not in PROFILE_WITHOUT_CATEGORY:
            raise DomainError(f'profile-only file {slug} is reached by no category and is not declared in '
                              f'PROFILE_WITHOUT_CATEGORY')
    return {'_about': 'Generated by python -m omni_prod.domain_registry --write from docs/domains/*.md and '
                      'docs/domains/profiles/*.md. Do not edit.',
            'categories': dict(sorted(CATEGORY_DOMAIN.items())), 'category_profiles': dict(sorted(reachable.items())),
            'domains': domains, 'profile_only': only}


_CACHE: dict = {}


def _public(record: dict) -> dict:
    """A copy of a domain record without its site profile. The profiles are unverified drafts: the domain lookups that
    production code calls (domain_for, domain_by_slug) never carry one, so no reader gets a profile by reading a
    domain. Only profile_for and profile_by_slug return it."""
    return {k: copy.deepcopy(v) for k, v in record.items() if k != 'profile'}


def load() -> dict:
    """The committed registry, parsed once per file version (path, mtime, size): the JSON is 580 KB and every intake and
    build lookup read it again. The result is shared: treat it as read-only. The record lookups below return copies."""
    st = DATA.stat()
    key = (str(DATA), st.st_mtime_ns, st.st_size)
    if _CACHE.get('key') != key:
        _CACHE['key'], _CACHE['data'] = key, json.loads(DATA.read_text(encoding='utf-8'))
    return _CACHE['data']


def domain_for(category: str | None) -> dict | None:
    """The domain record for an engine category; None when the category has no domain file (the caller records
    that). An unknown category is an error, never a silent None."""
    if category is None:
        return None
    data = load()
    if category not in data['categories']:
        raise DomainError(f'unknown category {category!r}')
    slug = data['categories'][category]
    return None if slug is None else _public(data['domains'][slug])


def domain_by_slug(slug: str | None) -> dict | None:
    """The domain record of a domain file's slug (a route records the slug). None for None; an unknown slug raises."""
    if slug is None:
        return None
    domains = load()['domains']
    if slug not in domains:
        raise DomainError(f'unknown domain {slug!r}')
    return _public(domains[slug])


def profile_for(category: str | None) -> dict | None:
    """The site profile {slug, name, profile} of an engine category: its domain's section 12, or its profile-only file.
    None for None; an unknown category raises."""
    if category is None:
        return None
    data = load()
    if category not in data['category_profiles']:
        raise DomainError(f'unknown category {category!r}: it has no site profile')
    return profile_by_slug(data['category_profiles'][category])


def profile_by_slug(slug: str | None) -> dict | None:
    """{slug, name, profile} of a domain or profile-only slug. None for None; an unknown slug raises."""
    if slug is None:
        return None
    data = load()
    if slug in data['domains']:
        d = data['domains'][slug]
        return copy.deepcopy({'slug': slug, 'name': d['name'], 'profile': d['profile']})
    if slug in data['profile_only']:
        return copy.deepcopy(data['profile_only'][slug])
    raise DomainError(f'unknown profile {slug!r}')


MAX_TRADE_WORDS = 40


def trade_words(domain: dict | None) -> list[str]:
    """The trade's Hebrew words a model may be given: only those the author did not mark 'not verified', at most 40."""
    if not domain:
        return []
    return [t['he'] for t in domain['terms'] if t['he_verified']][:MAX_TRADE_WORDS]


def _render(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=1) + '\n'


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument('--write', action='store_true')
    g.add_argument('--check', action='store_true')
    a = ap.parse_args(argv)
    try:
        text = _render(build())
    except DomainError as exc:
        print(f'::error title=domain registry::{exc}')
        return 1
    if a.write:
        DATA.write_text(text, encoding='utf-8')
        built = json.loads(text)
        print(f'::notice title=domain registry::{len(built["domains"])} domains and {len(built["profile_only"])} '
              f'profile-only files written')
        return 0
    if not DATA.exists() or DATA.read_text(encoding='utf-8') != text:
        print('::error title=domain registry::omni_prod/domain_registry.json differs from docs/domains; '
              'run python -m omni_prod.domain_registry --write')
        return 1
    built = json.loads(text)
    print(f'::notice title=domain registry::{len(built["domains"])} domains and {len(built["profile_only"])} profile-only '
          f'files, in step with docs/domains')
    return 0


if __name__ == '__main__':
    sys.exit(main())
