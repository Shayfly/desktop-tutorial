"""Clean a customer's PDF and read its text, in a child process with its own memory, CPU and time limits: the file is
untrusted input to a parser. pypdf only (pure Python); no model, no network."""
from __future__ import annotations

import io
import json
import logging
import os
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

from . import FileError, MAX_TEXT

_LOG = logging.getLogger(__name__)
MAX_PAGES = 30
TIMEOUT_SECONDS = 25
MEMORY_BYTES = 700 * 1024 * 1024
CPU_SECONDS = 20
MAX_OBJECTS = 50_000
FORBIDDEN = ('/JS', '/JavaScript', '/Launch', '/EmbeddedFile', '/EmbeddedFiles', '/AA', '/OpenAction', '/RichMedia',
             '/XFA', '/AF', '/EF', '/Metadata')
# taken off every object: they carry attached files or hidden records about the file, never anything a reader sees
STRIP = ('/AA', '/AF', '/EF', '/Metadata', '/PieceInfo')
# the marks a reader sees on a page are kept (a price written as a note must not vanish); only these keys of them
SHOWN = ('/Text', '/FreeText', '/Line', '/Square', '/Circle', '/Polygon', '/PolyLine', '/Highlight', '/Underline',
         '/Squiggly', '/StrikeOut', '/Stamp', '/Caret', '/Ink', '/Widget')
SHOWN_KEYS = ('/Type', '/Subtype', '/Rect', '/Contents', '/AP', '/AS', '/C', '/IC', '/CA', '/ca', '/F', '/DA', '/DS',
              '/Q', '/QuadPoints', '/L', '/Vertices', '/InkList', '/BS', '/BE', '/Border', '/RD', '/Name', '/Open',
              '/LE', '/FT', '/V', '/Ff', '/MK', '/CL', '/IT')
MAX_NOTES = 10
_WHY = {'encrypted': 'a password-protected PDF is not accepted; save it without a password',
        'too_many_pages': f'a PDF of at most {MAX_PAGES} pages is accepted',
        'active_content': 'the PDF holds scripts or attached files that could not be removed',
        'pdf_unavailable': 'this server cannot check PDF files right now',
        'unreadable_pdf': 'the PDF could not be read'}


def clean(data: bytes) -> tuple[bytes, dict]:
    """(the rewritten file, {pages, has_text, text}); FileError with its reason otherwise."""
    with tempfile.TemporaryDirectory(prefix='omni-pdf-') as td:
        source, target = Path(td) / 'in.pdf', Path(td) / 'out.pdf'
        source.write_bytes(data)
        # the parent's library path goes to the child: an interpreter that needs it to start gets it either way
        # this package's own root first: a parent started with '' on its path (python -c) still finds itself
        env = {'PYTHONPATH': os.pathsep.join([str(Path(__file__).resolve().parents[2]), *(p for p in sys.path if p)]),
               **{k: os.environ[k] for k in ('PATH', 'LD_LIBRARY_PATH') if k in os.environ}}
        try:
            run = subprocess.run([sys.executable, '-m', 'omni_prod.customer_files.pdf', str(source), str(target)],
                                 capture_output=True, timeout=TIMEOUT_SECONDS, env=env, cwd=td)
        except subprocess.TimeoutExpired as exc:
            _LOG.warning('CUSTOMER_FILES the PDF child passed its %s seconds', TIMEOUT_SECONDS)
            raise FileError('unreadable_pdf', 'the PDF took too long to read') from exc
        except OSError as exc:
            _LOG.error('CUSTOMER_FILES the PDF child did not start: %s', type(exc).__name__)
            raise FileError('pdf_unavailable', _WHY['pdf_unavailable'], 503) from exc
        said = run.stderr.decode('utf-8', 'replace').strip()[-300:]       # exception types only (_main, _quiet)
        try:
            answer = json.loads(run.stdout.decode('utf-8'))
        except ValueError as exc:
            _LOG.error('CUSTOMER_FILES the PDF child ended with %s and no answer: %s', run.returncode, said)
            if run.returncode < 0:                                        # killed: the file passed the child's limits
                raise FileError('unreadable_pdf', _WHY['unreadable_pdf']) from exc
            raise FileError('pdf_unavailable', _WHY['pdf_unavailable'], 503) from exc
        if 'error' in answer:
            _LOG.warning('CUSTOMER_FILES the PDF was refused (%s): %s', answer['error'], said)
            raise FileError(answer['error'], _WHY[answer['error']])
        return target.read_bytes(), answer


def _strip(writer) -> None:
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject, NameObject
    stack, count = list(writer._objects), 0
    while stack and count <= MAX_OBJECTS:
        obj = stack.pop()
        count += 1
        if isinstance(obj, DictionaryObject):
            for key in STRIP:
                obj.pop(NameObject(key), None)
            stack.extend(v for v in obj.values() if not isinstance(v, IndirectObject))
        elif isinstance(obj, ArrayObject):
            stack.extend(v for v in obj if not isinstance(v, IndirectObject))


def _shown_marks(page, notes: list) -> None:
    """The page's annotations reduced to what a reader sees; their words go to `notes` (the page's own text does not
    hold them). Links, attachments, media and every action are dropped."""
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject
    kept = ArrayObject()
    for ref in page.get('/Annots') or ():
        mark = ref.get_object()
        if not isinstance(mark, DictionaryObject) or str(mark.get('/Subtype')) not in SHOWN:
            continue
        kept.append(DictionaryObject({NameObject(k): mark.raw_get(k) for k in SHOWN_KEYS if k in mark}))
        said = mark.get('/V' if mark.get('/Subtype') == '/Widget' else '/Contents')
        said = ' '.join(str(said).split())[:200] if isinstance(said, TextStringObject) else ''
        if said and said not in notes and len(notes) < MAX_NOTES:
            notes.append(said)
    page.pop(NameObject('/Annots'), None)
    if kept:
        page[NameObject('/Annots')] = kept


def _hidden_layers(catalog) -> set[int]:
    """The object numbers of the layers the file opens with switched off."""
    layers = catalog.get('/OCProperties')
    if layers is None:
        return set()
    layers = layers.get_object()
    view = layers.get('/D') or {}
    view = view.get_object() if hasattr(view, 'get_object') else view
    numbers = lambda key, of: {r.idnum for r in (of.get(key) or ()) if hasattr(r, 'idnum')}
    if view.get('/BaseState') == '/OFF':
        return numbers('/OCGs', layers) - numbers('/ON', view)
    return numbers('/OFF', view)


def _visible_only(page, off: set, owner) -> None:
    """Take what a hidden layer draws out of the page, on a copy that is only read for its text."""
    from pypdf.generic import ContentStream, DecodedStreamObject

    def hidden(ref) -> bool:
        if ref is None:
            return False
        if getattr(ref, 'idnum', None) in off:
            return True
        obj = ref.get_object()
        members = obj.get('/OCGs') if obj.get('/Type') == '/OCMD' else None
        members = [members] if hasattr(members, 'idnum') else list(members or ())
        return bool(members) and all(getattr(m, 'idnum', None) in off for m in members)

    def resolved(value):
        return value.get_object() if hasattr(value, 'get_object') else value

    seen: set = set()

    def filtered(content, resources):
        properties, drawn = (resolved(resolved(resources).get(k) or {}) for k in ('/Properties', '/XObject'))
        stream, stack, kept = ContentStream(content, owner), [], []
        for operands, operator in stream.operations:
            if operator in (b'BDC', b'BMC'):
                off_here = operator == b'BDC' and operands[0] == '/OC' and operands[1] in properties \
                    and hidden(properties.raw_get(operands[1]))
                stack.append(off_here or any(stack))
            elif operator == b'EMC' and stack:
                stack.pop()
            elif any(stack):
                continue
            elif operator == b'Do' and operands[0] in drawn:
                thing = drawn[operands[0]]
                if '/OC' in thing and hidden(thing.raw_get('/OC')):
                    continue
                if thing.get('/Subtype') == '/Form':              # a layer may be switched off inside a form too
                    form(drawn.raw_get(operands[0]), thing, resources)
            kept.append((operands, operator))
        stream.operations = kept
        return stream

    def form(ref, thing, inherited) -> None:
        number = getattr(ref, 'idnum', None)
        if number is None or number in seen or len(seen) >= MAX_OBJECTS:
            return
        seen.add(number)
        stream = filtered(thing, thing.get('/Resources') or inherited)
        copy = DecodedStreamObject()
        copy.update({k: v for k, v in thing.items() if k not in ('/Filter', '/DecodeParms', '/Length')})
        copy.set_data(stream.get_data())
        owner._replace_object(ref, copy)

    content = page.get_contents()
    if content is None:
        return
    page.replace_contents(filtered(content, page.get('/Resources') or {}))


def _forbidden_left(writer) -> str | None:
    from pypdf.generic import ArrayObject, DictionaryObject, IndirectObject
    stack, count = list(writer._objects), 0
    while stack:
        obj = stack.pop()
        count += 1
        if count > MAX_OBJECTS:
            return 'too many objects to check'
        if isinstance(obj, DictionaryObject):
            for key, value in obj.items():
                if str(key) in FORBIDDEN:
                    return str(key)
                if str(key) in ('/S', '/Type', '/Subtype') and str(value) in ('/JavaScript', '/Launch', '/EmbeddedFile'):
                    return str(value)
                if not isinstance(value, IndirectObject):     # indirect ones are in the writer's own list
                    stack.append(value)
        elif isinstance(obj, ArrayObject):
            stack.extend(v for v in obj if not isinstance(v, IndirectObject))
    return None


def _work(data: bytes) -> tuple[bytes | None, dict]:
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import NameObject
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted:
        return None, {'error': 'encrypted'}
    if len(reader.pages) > MAX_PAGES:
        return None, {'error': 'too_many_pages'}
    writer, notes = PdfWriter(), []
    for page in reader.pages:
        for key in ('/AA', '/Metadata', '/PieceInfo'):
            page.pop(NameObject(key), None)
        _shown_marks(page, notes)
        writer.add_page(page)
    layers = reader.trailer['/Root'].get('/OCProperties')
    if layers is not None:                      # which layers are shown: without it a hidden old price would appear
        writer._root_object[NameObject('/OCProperties')] = writer._add_object(layers.get_object().clone(writer))
    _strip(writer)
    writer.compress_identical_objects(remove_duplicates=True, remove_unreferenced=True)
    out = io.BytesIO()
    writer.write(out)
    if _forbidden_left(writer):
        return None, {'error': 'active_content'}
    reading = PdfReader(io.BytesIO(out.getvalue()))
    off = _hidden_layers(reading.trailer['/Root'])
    if off:                                     # read what a visitor sees, not what the file hides
        seen = PdfWriter(clone_from=reading)
        off = _hidden_layers(seen._root_object)
        for page in seen.pages:
            _visible_only(page, off, seen)
        copy = io.BytesIO()
        seen.write(copy)
        reading = PdfReader(io.BytesIO(copy.getvalue()))
    lines = []
    for page in reading.pages:
        for line in (page.extract_text() or '').split('\n'):
            line = ' '.join(''.join(c for c in line if c.isprintable()).split())
            if line:
                lines.append(line[:200])
        if sum(map(len, lines)) > MAX_TEXT:
            break
    text = '\n'.join(lines)[:MAX_TEXT]
    warnings = (['notes'] if notes else []) + (['hidden_layers'] if off else [])
    return out.getvalue(), {'pages': len(reader.pages), 'has_text': bool(text), 'text': text, 'notes': notes,
                            'warnings': warnings}


def _main(source: str, target: str) -> None:
    try:
        import resource
        resource.setrlimit(resource.RLIMIT_AS, (MEMORY_BYTES, MEMORY_BYTES))
        resource.setrlimit(resource.RLIMIT_CPU, (CPU_SECONDS, CPU_SECONDS))
    except (ImportError, OSError, ValueError) as exc:      # said, not hidden: the wall-clock timeout still bounds it
        print(f'pdf: resource limits not set ({type(exc).__name__})', file=sys.stderr)
    try:
        body, answer = _work(Path(source).read_bytes())
    except Exception as exc:  # noqa: BLE001 -- any parser failure on an untrusted file is one refusal
        print(f'pdf: {type(exc).__name__}', file=sys.stderr)
        body, answer = None, {'error': 'unreadable_pdf'}
    if body is not None:
        Path(target).write_bytes(body)
    sys.stdout.write(json.dumps(answer))


def _quiet() -> None:
    """The parser's own warnings quote the file: in the child none of them may reach stderr, which the server logs."""
    warnings.simplefilter('ignore')
    logging.disable(logging.CRITICAL)


if __name__ == '__main__':
    _quiet()
    _main(sys.argv[1], sys.argv[2])
