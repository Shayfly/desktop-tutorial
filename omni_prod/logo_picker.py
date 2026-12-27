"""The customer's logo in the chat (the owner, 2026-11-30): three cheap sketches, the customer picks one, only that one is
finalised, and the kit lands in the built site. This module is the seam between omni_prod/brand_logo (the design work,
unchanged: the caps, the ledger, the ASCII guard) and the conversation (the brief, the routes, the build).

State, in the brief (`brief.assets['logo_design']`, no bytes): the sketches' ids, hashes and storage keys, the counters
of the cap, the chosen sketch and the kit's hash. Bytes live in the artifact store under `logo/<account>/<project>/`.
An uploaded logo wins (brand_logo's rule): the card is not offered and a recorded choice is not applied.

The approved brief carries ONE line for the build (`lines`): the kit's hash and the chosen direction. The build reads the
kit back from the store by that hash (`install`), places its files under `assets/brand/` and replaces the markers
`148ai-asset://logo-trace/<name>` (the header logo, the favicons, the apple-touch icon, the share image). The colours
the kit's palette gives are the brief's Design colours (`colours_clause`), so the page's design contract is the logo's.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from decimal import Decimal

# brand_logo needs PIL, numpy, vtracer and fontTools: it is imported where it is used, so a page render or a brief that
# has no logo never loads it.

DIRECTIONS = ('minimal', 'illustrated', 'classic')
KEY = 'logo_design'
MARKER_PREFIX = '148ai-asset://logo-trace/'
LINE_PREFIX = 'Generated logo kit: '
_LINE = re.compile(r'(?<!\S)Generated logo kit: sha256=([a-f0-9]{64}); sketch=(sk_\d{1,3}); '
                   r'direction=(minimal|illustrated|classic)\.')
MAX_CHANGE = 120
SYSTEM_FIELD = ('Name the business field of the request below in 2 to 5 plain English words (for example "family '
                'bakery" or "hair salon"). Answer with the words only, no name, no quotes.')
SYSTEM_CHANGE = ('Translate the requested change to a logo below into one short plain English sentence fragment. '
                 'Answer with the words only.')

# marker name -> (the kit's file, the site path). The ICO is not carried: the repository holds text and PNG/JPEG/WebP
# only (repository_assets), and every current browser takes the PNG and SVG favicons.
SITE_FILES = {
    'logo': ('brand/logo-light.svg', 'assets/brand/logo-light.svg'),
    'logo-dark': ('brand/logo-dark.svg', 'assets/brand/logo-dark.svg'),
    'favicon': ('brand/favicon.svg', 'assets/brand/favicon.svg'),
    'favicon-16': ('brand/favicon-16.png', 'assets/brand/favicon-16.png'),
    'favicon-32': ('brand/favicon-32.png', 'assets/brand/favicon-32.png'),
    'favicon-48': ('brand/favicon-48.png', 'assets/brand/favicon-48.png'),
    'apple-touch': ('brand/icon-180.png', 'assets/brand/apple-touch-icon.png'),
    'icon-192': ('brand/icon-192.png', 'assets/brand/icon-192.png'),
    'icon-512': ('brand/icon-512.png', 'assets/brand/icon-512.png'),
    'og': ('brand/og-image.png', 'assets/brand/og-image.png'),
}
LABEL_EN = {'minimal': 'Minimal', 'illustrated': 'Illustrated', 'classic': 'Classic'}


def marker(name: str) -> str:
    """The address a page writes for one kit file: `148ai-asset://logo-trace/<n>`, n the file's number in SITE_FILES. The
    rights registry knows a placeholder only as `<prefix><number>` (rights_sources._matches), so a name in the address
    would be an unknown source; the number is the file."""
    if name not in SITE_FILES:
        raise KeyError(f'no logo kit file named {name!r}')
    return f'{MARKER_PREFIX}{list(SITE_FILES).index(name) + 1}'


class LogoError(ValueError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


# ---- the state in the brief ---------------------------------------------------------------------------------------
def _record(brief) -> dict | None:
    return brief.assets.get(KEY)


def uploaded(brief) -> bool:
    return bool(brief.assets.get('logo'))


def needed(brief) -> bool:
    """A website whose customer has no logo of their own and has not said "no logo" / "I will upload later"."""
    from . import discovery as d
    if uploaded(brief) or not d.is_website(brief):
        return False
    return brief.values().get('logo') not in ('none', 'later', 'uploaded')


def business_name(brief) -> str | None:
    """The business name the customer gave (a declared one, else a quoted one). None: the platform never picks it."""
    from . import discovery as d
    from .site_content import facts as Fx
    sheet = Fx.fact_sheet(d.build_prompt(brief)[0])
    return sheet.name or next(iter(sheet.name_candidates), None)


def view(brief, lang: str = 'he') -> dict | None:
    """The card the conversation carries. No bytes, no candidates (the browser asks `GET .../logo`). None: no card."""
    rec = _record(brief)
    if uploaded(brief):
        return None
    if rec is None:
        if not needed(brief):
            return None
        name = business_name(brief)
        return {'state': 'needs_name' if name is None else 'available', 'name': name, 'cap': _cap_view(None)}
    he = lang != 'en'
    base = {'state': rec['status'], 'name': (rec.get('logo_brief') or {}).get('name'), 'cap': _cap_view(rec)}
    if rec['status'] == 'chosen':
        c = rec['chosen']
        base['chosen'] = {'sketch_id': c['sketch_id'], 'direction': c['direction'],
                          'label': kit_label(c['direction'], he), 'reconfirm': bool(c.get('needs_customer_reconfirm')),
                          'palette': c['palette']}
    return base


LABEL_HE = {'minimal': 'מינימליסטי', 'illustrated': 'מאויר', 'classic': 'קלאסי'}      # the same words as brand_logo.compose


def kit_label(direction: str, he: bool) -> str:
    return LABEL_HE[direction] if he else LABEL_EN[direction]


def _cap_view(rec) -> dict:
    from .brand_logo.sketcher import SketchCap
    cap = SketchCap.from_env()
    used = (rec or {}).get('revision_calls', 0)
    return {'sketches': cap.sketches, 'revisions': cap.revisions, 'revisions_left': max(0, cap.revisions - used)}


# ---- the store ----------------------------------------------------------------------------------------------------
class LogoStore:
    """The artifact store, under `logo/<account>/<project>/`: the same bucket the attachments use."""

    def __init__(self, store, account_id: str, project_id: str):
        if not str(account_id).strip() or not str(project_id).strip():
            raise ValueError('a logo store needs the account and the project')
        self.store, self.prefix = store, f'logo/{account_id}/{project_id}/'

    def _put(self, name: str, data: bytes) -> str:
        key = self.prefix + name
        stored = self.store.put_bytes(key, data)
        digest = hashlib.sha256(data).hexdigest()
        if getattr(stored, 'sha256', digest) != digest:
            raise LogoError('integrity', 'the storage digest does not match')
        return key

    def put_sketch(self, sk) -> str:
        return self._put(f'sketch-{sk.sha256[:32]}.png', sk.png)

    def put_kit(self, data: bytes) -> str:
        return self._put(f'kit-{hashlib.sha256(data).hexdigest()}.zip', data)

    def get(self, key: str, sha256: str) -> bytes:
        if not key.startswith(self.prefix):
            raise LogoError('foreign_key', 'a stored logo file of another project was named')
        try:
            data = self.store.get_bytes(key)
        except Exception as exc:                      # the bucket's own errors differ; a missing file is one named error here
            raise LogoError('file_missing', f'a stored logo file could not be read ({type(exc).__name__})') from None
        if hashlib.sha256(data).hexdigest() != sha256:
            raise LogoError('integrity', 'a stored logo file does not match its checksum')
        return data

    def get_kit(self, sha256: str) -> bytes:
        return self.get(f'{self.prefix}kit-{sha256}.zip', sha256)


def pack(kit) -> bytes:
    """The kit as one zip, byte-stable (sorted, fixed timestamps): the same files always give the same hash."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zf:
        for name in sorted(kit.files):
            zf.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), kit.files[name])
    return out.getvalue()


def unpack(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {n: zf.read(n) for n in zf.namelist()}


# ---- the brief for the image model --------------------------------------------------------------------------------
def _english(text: str, translate, system_note: str) -> str:
    text = ' '.join(str(text or '').split())
    if not text:
        raise LogoError('no_words', 'there are no words to describe the business or the change')
    if text.isascii():
        return text[:MAX_CHANGE if system_note == 'change' else 80]
    if translate is None:
        raise LogoError('translation_unavailable', 'the words are not English and no translation is available')
    out = ' '.join(str(translate(text) or '').split()).strip(' "\'.')
    if not out or not out.isascii():
        raise LogoError('translation_failed', 'the translation did not come back as plain English')
    return out[:MAX_CHANGE if system_note == 'change' else 80]


def logo_brief_for(brief, translate):
    """What the image model is told: the business field in English (one translation call, ASCII checked), the colours the
    customer stated. The business name is NOT part of it as far as the model is concerned (brand_logo never sends it)."""
    from . import discovery as d
    from . import vertical_palettes as VP
    from .brand_logo.sketcher import LogoBrief
    from .site_content import facts as Fx
    name = business_name(brief)
    if name is None:
        raise LogoError('needs_name', 'the business name is not known yet; the logo is set from it')
    request = Fx.request_text(d.build_prompt(brief)[0])
    field_en = _english(request[:300], translate, 'field')
    who = VP.identify(request)
    colours = tuple(c for c in (d.palette_css(brief.values().get('color', 'category')) or ())[:3] if c.isascii())
    return LogoBrief(name=name, category=who['palette_category'], field_en=field_en, colours=colours)


def _brief_dict(lb) -> dict:
    return {'name': lb.name, 'category': lb.category, 'field_en': lb.field_en, 'character_en': lb.character_en,
            'audience_en': lb.audience_en, 'colours': list(lb.colours)}


def _brief_from(d: dict):
    from .brand_logo.sketcher import LogoBrief
    return LogoBrief(name=d['name'], category=d['category'], field_en=d['field_en'], character_en=d.get('character_en', ''),
                     audience_en=d.get('audience_en', ''), colours=tuple(d.get('colours') or ()))


def build_id_of(project_id: str) -> str:
    return f'logo_{project_id}'


def _session(rec: dict | None, lb, *, project_id: str, provider, ledger, store: LogoStore):
    from .brand_logo.sketcher import Sketch, SketchCap, SketchSession
    s = SketchSession(brief=lb, build_id=build_id_of(project_id), provider=provider, ledger=ledger, cap=SketchCap.from_env())
    if rec:
        s.first_round_calls, s.revision_calls = rec['first_round_calls'], rec['revision_calls']
        s.calls = rec['calls']
        for e in rec['sketches']:
            s.sketches[e['id']] = Sketch(id=e['id'], direction=e['direction'], png=store.get(e['key'], e['sha256']),
                                         sha256=e['sha256'], model=e['model'], cost_usd=Decimal(e['cost_usd']),
                                         call_no=e['call_no'], revision_of=e.get('revision_of'),
                                         change_en=e.get('change_en', ''))
    return s


def _entry(key: str, sk) -> dict:
    return {'id': sk.id, 'direction': sk.direction, 'key': key, 'sha256': sk.sha256, 'model': sk.model,
            'cost_usd': str(sk.cost_usd), 'call_no': sk.call_no, 'revision_of': sk.revision_of, 'change_en': sk.change_en}


def _save(brief, rec: dict, lb, s, store: LogoStore, new: list) -> None:
    known = {e['id']: e for e in rec.get('sketches', ())}
    for sk in new:
        known[sk.id] = _entry(store.put_sketch(sk), sk)
    rec.update(status='offered', logo_brief=_brief_dict(lb), sketches=[known[k] for k in sorted(known, key=lambda i: int(i[3:]))],
               first_round_calls=s.first_round_calls, revision_calls=s.revision_calls, calls=s.calls,
               spent_usd=str(s.spent_usd))
    brief.assets[KEY] = rec


# ---- the customer's steps -----------------------------------------------------------------------------------------
def offer(brief, *, project_id: str, provider, ledger, store: LogoStore, translate) -> dict:
    """The first round: three cheap sketches (paid, capped, ledgered). Once only: a second ask returns the first."""
    if uploaded(brief):
        raise LogoError('uploaded_logo_wins', 'the customer uploaded a logo: it is used as it is, no sketch is made')
    if not needed(brief):
        raise LogoError('not_needed', 'this request does not need a logo made')
    rec = _record(brief)
    if rec and rec.get('sketches'):
        raise LogoError('already_offered', 'the three options were already made for this request')
    lb = logo_brief_for(brief, translate)
    s = _session(None, lb, project_id=project_id, provider=provider, ledger=ledger, store=store)
    made = s.first_round()
    _save(brief, {}, lb, s, store, made)
    return grid(brief, store)


def revise(brief, sketch_id: str, change: str, *, project_id: str, provider, ledger, store: LogoStore, translate) -> dict:
    """One change to one sketch: one more cheap sketch, against the cap of revisions."""
    rec = _record(brief)
    if not rec or rec['status'] != 'offered':
        raise LogoError('nothing_offered', 'there are no options to change')
    lb = _brief_from(rec['logo_brief'])
    from .brand_logo.guard import assert_ascii
    change_en = _english(change, translate, 'change')
    assert_ascii(change_en, 'the requested logo change')
    s = _session(rec, lb, project_id=project_id, provider=provider, ledger=ledger, store=store)
    if sketch_id not in s.sketches:
        raise LogoError('unknown_sketch', f'there is no option {sketch_id!r}')
    sk = s.revise(sketch_id, change_en)
    _save(brief, dict(rec), lb, s, store, [sk])
    return grid(brief, store)


def choose(brief, sketch_id: str, *, project_id: str, provider, ledger, store: LogoStore) -> dict:
    """The customer's pick: ONLY this sketch is traced; the kit is built, stored by its hash and recorded in the brief."""
    rec = _record(brief)
    if not rec or rec['status'] not in ('offered', 'chosen'):
        raise LogoError('nothing_offered', 'there are no options to choose from')
    lb = _brief_from(rec['logo_brief'])
    s = _session(rec, lb, project_id=project_id, provider=provider, ledger=ledger, store=store)
    if sketch_id not in s.sketches:
        raise LogoError('unknown_sketch', f'there is no option {sketch_id!r}')
    from .brand_logo import kit as kit_mod, vector_fallback
    # a raster provider (Google) has no vector model to ask: no fallback is wired, and a trace that misses its criterion is
    # refused loudly by kit.finalize (VectorFallbackRefused) -- never a second provider, never a raster image read as SVG
    fallback = (vector_fallback.make_fallback(provider, brief=lb, build_id=s.build_id, ledger=ledger)
                if provider is not None and not getattr(provider, 'raster_only', False) else None)
    kit = kit_mod.finalize_from_session(s, sketch_id, brief=lb, vector_fallback=fallback)
    data = pack(kit)
    store.put_kit(data)
    sk = s.sketches[sketch_id]
    rec = dict(rec)
    rec.update(status='chosen', chosen={
        'sketch_id': sketch_id, 'direction': sk.direction, 'kit_sha256': hashlib.sha256(data).hexdigest(),
        'palette': {k: kit.palette[k] for k in ('primary', 'accent', 'background', 'ink')},
        'trace_method': kit.evidence['trace']['method'], 'vector_fallback_calls': kit.evidence['vector_fallback_calls'],
        'needs_customer_reconfirm': bool(kit.evidence.get('needs_customer_reconfirm'))},
        spent_usd=str(s.spent_usd))
    brief.assets[KEY] = rec
    return {'logo_svg': kit.files['brand/logo-light.svg'].decode('utf-8'), 'chosen': rec['chosen']}


def decline(brief) -> None:
    """"No thanks, keep the text logo": the customer's own choice, recorded; nothing is paid or built."""
    if uploaded(brief):
        raise LogoError('uploaded_logo_wins', 'the customer uploaded a logo')
    if not needed(brief):
        raise LogoError('not_needed', 'this request does not need a logo made')
    brief.assets[KEY] = {'status': 'declined'}


def grid(brief, store: LogoStore) -> dict:
    """The pick grid (brand_logo.compose.pick_grid) from the stored sketches: pure data the chat renders."""
    from .brand_logo import compose
    rec = _record(brief)
    if not rec or rec['status'] not in ('offered', 'chosen'):
        raise LogoError('nothing_offered', 'there are no options to show')
    lb = _brief_from(rec['logo_brief'])
    s = _session(rec, lb, project_id='-', provider=None, ledger=None, store=store)
    return compose.pick_grid(s)


def chosen_logo_svg(brief, store: LogoStore) -> str:
    rec = _record(brief)
    if not rec or rec['status'] != 'chosen':
        raise LogoError('nothing_chosen', 'no logo was chosen')
    return unpack(store.get_kit(rec['chosen']['kit_sha256']))['brand/logo-light.svg'].decode('utf-8')


# ---- the approved brief --------------------------------------------------------------------------------------------
def active(brief) -> dict | None:
    """The chosen logo, when it applies: not when the customer's own upload exists (it wins)."""
    rec = _record(brief)
    if uploaded(brief) or not rec or rec.get('status') != 'chosen' or brief.values().get('logo') in ('none', 'later'):
        return None
    return rec['chosen']


def colours_clause(brief) -> str | None:
    """The Design colours the logo gives, unless the customer stated colours themselves (their words win)."""
    c = active(brief)
    if c is None:
        return None
    if (brief.fields.get('color') or {}).get('source') in ('answer', 'message') and brief.values().get('color') != 'category':
        return None
    from .brand_logo import palette as palette_mod
    return palette_mod.colours_clause(c['palette'])


def lines(brief) -> list[str]:
    c = active(brief)
    if c is None:
        return []
    return [f'{LINE_PREFIX}sha256={c["kit_sha256"]}; sketch={c["sketch_id"]}; direction={c["direction"]}. '
            f'The logo the customer chose is a generated kit (148AI made it; the business name is set from a library '
            f'font). Show it in the header as <img src="{marker("logo")}" alt="the business name">; do not draw another '
            f'logo. The worker places its files and replaces the markers {MARKER_PREFIX}<number>.']


def binding_from_prompt(prompt: str) -> dict | None:
    """The kit line of the LAST generated brief block only: the same line typed in the customer's own request is nothing."""
    from .photo_picker import _decisions
    m = _LINE.search(_decisions(prompt))
    return {'sha256': m.group(1), 'sketch': m.group(2), 'direction': m.group(3)} if m else None


# ---- the build -----------------------------------------------------------------------------------------------------
class KitTransform:
    """Markers -> the kit's files, after generation and after every repair; the reverse for what a model reads. Wraps
    the transform already installed (the same shape as generated_images._Transform)."""

    def __init__(self, inner, files: dict[str, bytes], sha256: str):
        from .repository_assets import envelope
        self._inner, self.sha256 = inner, sha256
        self._markers = {marker(n): path for n, (_, path) in SITE_FILES.items()}
        self._files = {}
        for name, (kit_name, path) in SITE_FILES.items():
            if kit_name not in files:
                raise LogoError('kit_incomplete', f'the logo kit has no {kit_name}')
            data = files[kit_name]
            self._files[path] = data.decode('utf-8') if path.endswith('.svg') else envelope(data, 'image/png')
        self._rx = re.compile('|'.join(re.escape(m) + r'(?![\w-])' for m in sorted(self._markers, key=len, reverse=True)))

    def __call__(self, repo):
        from .repository_assets import is_envelope
        repo = self._inner(repo) if self._inner is not None else repo
        out = {p: (self._rx.sub(lambda m: self._markers[m.group(0)], t) if isinstance(t, str) and not is_envelope(t) else t)
               for p, t in repo.items()}
        out.update(self._files)
        return out

    def redact(self, repo):
        from .repository_assets import is_envelope
        back = {path: m for m, path in self._markers.items()}
        rx = re.compile('|'.join(re.escape(p) for p in sorted(back, key=len, reverse=True)))
        out = {p: (rx.sub(lambda m: back[m.group(0)], t) if isinstance(t, str) and not is_envelope(t) else t)
               for p, t in repo.items() if p not in self._files}
        inner = getattr(self._inner, 'redact', None)
        return inner(out) if inner else out

    def redact_text(self, text):
        inner = getattr(self._inner, 'redact_text', None)
        return inner(text) if inner else text

    def __getattr__(self, name):
        if self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


def install(engine, *, prompt: str, store, project_id: str, account_id: str) -> dict | None:
    """Read the approved brief's kit line and put the kit's transform on the engine. No line: nothing, returns None. A
    kit that is missing or whose hash changed raises: a page that promised the customer's logo never ships without it."""
    bound = binding_from_prompt(prompt)
    if bound is None:
        return None
    if store is None:
        raise LogoError('storage_required', 'an approved logo kit requires durable storage')
    files = unpack(LogoStore(store, account_id, project_id).get_kit(bound['sha256']))
    core = getattr(engine, 'core', engine)
    core.repository_transform = KitTransform(getattr(core, 'repository_transform', None), files, bound['sha256'])
    core.logo_kit = bound
    core.logo_kit_files = files          # the kit's own files (site_art composites the real lockup on the share scene)
    return bound


# ---- the page head (the section library calls it) ------------------------------------------------------------------
def head_links() -> str:
    """The favicons, the apple-touch icon and the share image of a page that carries the kit (markers, replaced by
    KitTransform). og:image is the site's own relative path: the platform has no domain to make it absolute."""
    return (f'<link rel="icon" href="{marker("favicon")}" type="image/svg+xml">'
            f'<link rel="icon" href="{marker("favicon-32")}" type="image/png" sizes="32x32">'
            f'<link rel="icon" href="{marker("favicon-16")}" type="image/png" sizes="16x16">'
            f'<link rel="apple-touch-icon" href="{marker("apple-touch")}" sizes="180x180">'
            f'<meta property="og:image" content="{marker("og")}">')
