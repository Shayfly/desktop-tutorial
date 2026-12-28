"""Clean a customer's PDF and read its text, in a child process with its own memory, CPU and time limits: the file is
untrusted input to a parser. pypdf only (pure Python); no model, no network."""
from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from . import FileError, MAX_TEXT

MAX_PAGES = 30
TIMEOUT_SECONDS = 25
MEMORY_BYTES = 700 * 1024 * 1024
CPU_SECONDS = 20
MAX_OBJECTS = 50_000
FORBIDDEN = ('/JS', '/JavaScript', '/Launch', '/EmbeddedFile', '/EmbeddedFiles', '/AA', '/OpenAction', '/RichMedia',
             '/XFA')
_WHY = {'encrypted': 'a password-protected PDF is not accepted; save it without a password',
        'too_many_pages': f'a PDF of at most {MAX_PAGES} pages is accepted',
        'active_content': 'the PDF holds scripts or attached files that could not be removed',
        'unreadable_pdf': 'the PDF could not be read'}


def clean(data: bytes) -> tuple[bytes, dict]:
    """(the rewritten file, {pages, has_text, text}); FileError with its reason otherwise."""
    with tempfile.TemporaryDirectory(prefix='omni-pdf-') as td:
        source, target = Path(td) / 'in.pdf', Path(td) / 'out.pdf'
        source.write_bytes(data)
        env = {'PYTHONPATH': os.pathsep.join(p for p in sys.path if p), 'PATH': os.environ.get('PATH', '')}
        try:
            run = subprocess.run([sys.executable, '-m', 'omni_prod.customer_files.pdf', str(source), str(target)],
                                 capture_output=True, timeout=TIMEOUT_SECONDS, env=env, cwd=td)
        except subprocess.TimeoutExpired as exc:
            raise FileError('unreadable_pdf', 'the PDF took too long to read') from exc
        try:
            answer = json.loads(run.stdout.decode('utf-8'))
        except ValueError as exc:
            raise FileError('unreadable_pdf', _WHY['unreadable_pdf']) from exc
        if 'error' in answer:
            raise FileError(answer['error'], _WHY[answer['error']])
        return target.read_bytes(), answer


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
    writer = PdfWriter()
    for page in reader.pages:
        for key in ('/AA', '/Annots', '/Metadata', '/PieceInfo'):
            page.pop(NameObject(key), None)
        writer.add_page(page)
    writer.compress_identical_objects(remove_orphans=True)
    out = io.BytesIO()
    writer.write(out)
    if _forbidden_left(writer):
        return None, {'error': 'active_content'}
    lines = []
    for page in PdfReader(io.BytesIO(out.getvalue())).pages:
        for line in (page.extract_text() or '').split('\n'):
            line = ' '.join(''.join(c for c in line if c.isprintable()).split())
            if line:
                lines.append(line[:200])
        if sum(map(len, lines)) > MAX_TEXT:
            break
    text = '\n'.join(lines)[:MAX_TEXT]
    return out.getvalue(), {'pages': len(reader.pages), 'has_text': bool(text), 'text': text}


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


if __name__ == '__main__':
    _main(sys.argv[1], sys.argv[2])
