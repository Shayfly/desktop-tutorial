"""The customer's files in the built site. Code writes the section, never a model: what the customer approved is the
text on the page (escaped), a download link and a player. The model and the build's content gates see the site without
it, so text of a customer's file is never read as an instruction; a check of its own starts the site and fetches every
file."""
from __future__ import annotations

import base64
import html
import json
import logging
import re

from . import (CARRIED_MAX_BYTES, FileError, FileStore, MIB, VIDEO_OUT_MAX_BYTES, allowed)

_LOG = logging.getLogger(__name__)
START, END = '<!-- 148ai-files:start -->', '<!-- 148ai-files:end -->'
_BLOCK = re.compile(re.escape(START) + r'.*?' + re.escape(END) + r'\n?', re.S)
PAGES = ('public/index.html', 'index.html', 'templates/index.html', 'static/index.html')
FAILURE_ID = 'customer-files'
POSTER_ROOM = 200_000
WORDS = {
    'he': {'title': 'קבצים', 'download': 'להורדה', 'video': 'סרטון'},
    'en': {'title': 'Files', 'download': 'Download', 'video': 'Video'},
    'ar': {'title': 'ملفات', 'download': 'تنزيل', 'video': 'فيديو'},
}
_PRICE = re.compile(r'^(?P<item>.*?\S)[\s.\-–:|]*?\s*(?P<price>(?:[₪$€]\s?\d[\d.,]*)|(?:\d[\d.,]*\s?(?:[₪$€]|ש"ח|ש״ח|NIS|شيكل)))$')
# the fixed server of a content site (site_content.render.APP_PY) knows no PDF and no byte ranges: two exact edits, only
# in a build that carries a file, and reversed for everything that reads the site without them
_APP_MARK = 'server_version = "148ai-site/1"'
_APP_EDITS = (
    ('TYPES[".mp4"] = "video/mp4"', 'TYPES[".pdf"] = "application/pdf"\nTYPES[".mp4"] = "video/mp4"'),
    ('        self.send_response(200)\n        self.send_header("Content-Type", kind)\n'
     '        self.send_header("Content-Length", str(len(data)))\n',
     '        first, last = 0, len(data) - 1\n'
     '        wanted = (self.headers.get("Range") or "").strip()\n'
     '        low, dash, high = wanted[6:].partition("-") if wanted.startswith("bytes=") else ("", "", "")\n'
     '        partial = bool(dash) and low.isdigit() and int(low) < len(data) and (not high or high.isdigit())\n'
     '        if partial:\n'
     '            first, last = int(low), min(int(high or last), last)\n'
     '            partial = first <= last\n'
     '        self.send_response(206 if partial else 200)\n'
     '        if partial:\n'
     '            self.send_header("Content-Range", "bytes %d-%d/%d" % (first, last, len(data)))\n'
     '            data = data[first:last + 1]\n'
     '        self.send_header("Accept-Ranges", "bytes")\n'
     '        self.send_header("Content-Type", kind)\n'
     '        self.send_header("Content-Length", str(len(data)))\n'),
)


def _server(source: str, *, add: bool) -> str:
    if _APP_MARK not in source:
        return source
    for plain, ours in _APP_EDITS:
        have, want = (plain, ours) if add else (ours, plain)
        if add and ours in source:
            continue
        if add and have not in source:
            raise FileError('server_changed', 'the fixed site server is not the one the file support was written for')
        source = source.replace(have, want)
    return source


def _rows(text: str) -> str:
    out, items = [], []

    def flush():
        if items:
            out.append('<ul style="list-style:none;padding:0">' + ''.join(items) + '</ul>')
            items.clear()

    for line in text.split('\n'):
        priced = _PRICE.match(line)
        if priced:
            items.append('<li style="display:flex;justify-content:space-between;gap:1rem;padding:.35rem 0;'
                         f'border-bottom:1px solid rgba(128,128,128,.25)"><span>{html.escape(priced["item"])}</span>'
                         f'<bdi>{html.escape(priced["price"])}</bdi></li>')
        else:
            flush()
            out.append(f'<p>{html.escape(line)}</p>')
    flush()
    return ''.join(out)


def block(entries: list[dict], lang: str, place: str) -> str:
    """One section for the files of one place. `entries`: {kind, name, path, poster, width, height, text, link}."""
    words = WORDS[lang]
    parts = []
    for e in entries:
        name = html.escape(e['name'])
        if e['kind'] == 'video':
            parts.append(f'<video controls preload="none" playsinline poster="{e["poster"]}" width="{e["width"]}" '
                         f'height="{e["height"]}" aria-label="{words["video"]}" '
                         'style="max-width:100%;height:auto;display:block;margin:0 auto">'
                         f'<source src="{e["path"]}" type="video/mp4"></video>')
            continue
        if e.get('text'):
            parts.append(_rows(e['text']))
        if e.get('path'):
            parts.append(f'<p><a href="{e["path"]}" download="{name}.pdf" style="display:inline-block;padding:.7rem '
                         f'1.2rem;border:2px solid currentColor;border-radius:.5rem">{words["download"]}: {name}</a></p>')
    title = place if place and place not in ('top', 'end') else words['title']
    return (f'{START}\n<section data-148ai-files dir="{"ltr" if lang == "en" else "rtl"}" style="max-width:40rem;'
            f'margin:2rem auto;padding:0 1rem;overflow-wrap:anywhere"><h2>{html.escape(title)}</h2>'
            + ''.join(parts) + f'</section>\n{END}\n')


def insert(page: str, entries: list[dict]) -> str:
    """The page with the customer's files at their places: 'top', 'end', or the section whose opening tag or heading
    holds the customer's words; no such section: a new one at the end, headed by those words."""
    page = _BLOCK.sub('', page)
    found = re.search(r'<html\b[^>]*\blang\s*=\s*["\']?([a-z]{2})', page, re.I)
    lang = found[1].lower() if found and found[1].lower() in WORDS else 'he'
    places: dict[str, list] = {}
    for e in entries:
        places.setdefault(e.get('place') or 'end', []).append(e)
    for place, group in places.items():
        at = None
        if place == 'top':
            first = re.search(r'</header\s*>|</section\s*>', page, re.I)
            at = first.end() if first else None
        elif place != 'end':
            for section in re.finditer(r'<section\b([^>]*)>(.*?)(</section\s*>)', page, re.S | re.I):
                heading = re.search(r'<h[1-4]\b[^>]*>(.*?)</h[1-4]\s*>', section[2], re.S | re.I)
                label = section[1] + ' ' + re.sub(r'<[^>]+>', ' ', heading[1] if heading else '')
                if place.lower() in label.lower():
                    at = section.start(3)
                    break
        text = block(group, lang, '' if at is not None else place)
        if at is None:
            end = re.search(r'</main\s*>|<footer\b|</body\s*>', page, re.I)
            at = end.start() if end else len(page)
        page = page[:at] + text + page[at:]
    return page


class Carried:
    """The files of one build: the repository entries they add and the sections that name them."""

    def __init__(self, files: dict, entries: list[dict]):
        self.files, self.entries = files, entries       # files: path -> envelope

    def page_of(self, repo: dict) -> str | None:
        return next((p for p in PAGES if p in repo), None)

    def place(self, repo: dict) -> dict:
        from ..repository_assets import CUSTOMER_FILE
        out = {p: t for p, t in repo.items() if not CUSTOMER_FILE.fullmatch(p)}
        page = self.page_of(out)
        if page:
            out[page] = insert(out[page], self.entries)
        if 'app.py' in out:
            out['app.py'] = _server(out['app.py'], add=True)
        out.update(self.files)
        return out

    def remove(self, repo: dict) -> dict:
        from ..repository_assets import CUSTOMER_FILE
        out = {p: t for p, t in repo.items() if not CUSTOMER_FILE.fullmatch(p)}
        for page in PAGES:
            if page in out:
                out[page] = _BLOCK.sub('', out[page])
        if 'app.py' in out:
            out['app.py'] = _server(out['app.py'], add=False)
        return out

    def redact_text(self, text: str) -> str:
        text = _BLOCK.sub('', text)
        for envelope in self.files.values():
            text = text.replace(envelope, '[customer file]')
        return re.sub(r'148ai-binary:v1;mime=(?:application/pdf|video/mp4)[^\s"\']*', '[customer file]', text)


class Transform:
    def __init__(self, inner, carried: Carried):
        self._inner, self.files = inner, carried

    def __call__(self, repo):
        return self.files.place(self._inner(repo) if self._inner is not None else repo)

    def redact(self, repo):
        out = self.files.remove(repo)
        inner = getattr(self._inner, 'redact', None)
        return inner(out) if inner else out

    def redact_text(self, text):
        text = self.files.redact_text(text)
        inner = getattr(self._inner, 'redact_text', None)
        return inner(text) if inner else text

    def __getattr__(self, name):
        if self._inner is None:
            raise AttributeError(name)
        return getattr(self._inner, name)


# Runs inside the sandbox: the site starts, its page holds the section, and every file is fetched.
_SERVE_CHECK = r'''
import hashlib, json, os, subprocess, time, urllib.request
c = json.load(open(".omni/project.json"))
port = int(c["port"])
env = dict(os.environ, PORT=str(port), HOME="/tmp", DATA_DIR="/tmp", PYTHONDONTWRITEBYTECODE="1")
p = subprocess.Popen(c["start"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
def get(path, headers={}):
    with urllib.request.urlopen(urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), headers=headers), timeout=5) as a:
        return a.status, a.headers.get("Content-Type", ""), a.read()
verdict = "the site did not answer"
for _ in range(100):
    try:
        page = get("/")[2]
        break
    except Exception:
        time.sleep(0.1)
else:
    page = None
if page is not None:
    verdict = "OK" if b"data-148ai-files" in page else "the page at / does not hold the customer's files section"
    kinds = {".pdf": "application/pdf", ".mp4": "video/mp4", ".jpg": "image/jpeg"}
    for name in sorted(n for n in os.listdir("assets") if n.startswith("148ai-cf")):
        if verdict != "OK":
            break
        body = open(os.path.join("assets", name), "rb").read()
        want = kinds[os.path.splitext(name)[1]]
        try:
            status, ctype, got = get("/assets/" + name)
            if not ctype.startswith(want) or hashlib.sha256(got).hexdigest() != hashlib.sha256(body).hexdigest():
                verdict = "GET /assets/%s answered %r, %d bytes, not the %s file" % (name, ctype, len(got), want)
            elif name.endswith(".mp4"):
                status, ctype, got = get("/assets/" + name, {"Range": "bytes=0-1"})
                if status != 206 or got != body[:2]:
                    verdict = "GET /assets/%s with a Range header answered %d: a phone needs 206" % (name, status)
        except Exception as e:
            verdict = "GET /assets/%s failed: %s" % (name, e)
p.kill()
print("FILES-CHECK " + verdict)
'''


class FilesExecutor:
    """The gates inside judge the site without the files; then the files are checked on the running site."""

    def __init__(self, inner, carried: Carried):
        self._inner, self.files = inner, carried

    def __getattr__(self, name):
        return getattr(self._inner, name)

    def execute(self, *, repository, spec):
        from ..autonomous_core import AcceptanceFailure, ExecutionReport
        report = self._inner.execute(repository=self.files.remove(repository), spec=spec)
        if not report.passed:
            return report

        def failed(why):
            return ExecutionReport(False, (AcceptanceFailure(FAILURE_ID, why[:600], (
                "The platform adds the customer's files to the page file and needs the server to serve them.")),),
                report.build_log)

        if not self.files.page_of(repository):
            return failed(f'the page must be a file ({" or ".join(PAGES)}); the customer\'s files are added to it')
        from ..behavior_acceptance import find_in_chain
        from ..preview_smoke import PreviewReadyExecutor, staged_script
        from ..verification_verdict import reraise_control, unverified
        preview = find_in_chain(self._inner, PreviewReadyExecutor)
        run = getattr(getattr(preview, '_inner', None), '_run', None)
        if not callable(run):
            return unverified('CUSTOMER_FILES', 'no sandbox to start the site', report.build_log)
        try:
            staged, argv = staged_script(repository, 'customer_files', _SERVE_CHECK)
            output = str(run(staged, argv, 'preview-smoke').get('stdout') or '')
        except Exception as exc:
            reraise_control(exc)
            return unverified('CUSTOMER_FILES', f'the sandbox failed ({type(exc).__name__})', report.build_log)
        lines = [ln for ln in output.splitlines() if ln.startswith('FILES-CHECK ')]
        if lines != ['FILES-CHECK OK']:
            return failed(lines[0][12:] if lines else 'the files check did not report')
        return report


PROMPT = ("The customer's own files (verified by 148AI) are added to the page by the platform after you write it; do not "
          'add, link or describe them. Keep the home page as a file (public/index.html or index.html), not a string in '
          'the server. The server must answer GET /assets/<name> with the file\'s bytes and its Content-Type, including '
          '.pdf (application/pdf), .mp4 (video/mp4, with byte ranges: status 206 for a Range header) and .jpg.')


def collect(store: FileStore) -> Carried | None:
    """The approved files as repository entries. None when the customer chose none."""
    from ..repository_assets import customer_envelope
    from .video import transcode
    chosen = [m for m in store.list() if m['state'] == 'ready' and m.get('use')]
    if not chosen:
        return None
    files, entries, used = {}, [], 0
    docs = videos = 0
    for meta in sorted(chosen, key=lambda m: m['kind'] != 'pdf'):     # PDFs first: the video gets what is left
        entry = {'kind': meta['kind'], 'name': meta['name'].rsplit('.', 1)[0] or 'file', 'place': meta.get('place')}
        if meta['kind'] == 'pdf':
            entry['text'] = meta['use'].get('read') or ''
            if meta['use'].get('link'):
                docs += 1
                path = f'assets/148ai-cfdoc-{docs}.pdf'
                files[path] = customer_envelope(path, store.read(meta))
                entry['path'], used = path, used + meta['size']
        else:
            videos += 1
            room = min(VIDEO_OUT_MAX_BYTES, CARRIED_MAX_BYTES - used - POSTER_ROOM)
            if room < MIB // 2:
                raise FileError('files_too_heavy', 'the files of this site are too heavy together; remove one', 413)
            out, poster, width, height = transcode(store.read(meta), seconds=meta['info']['seconds'], max_bytes=room)
            path, still = f'assets/148ai-cfvideo-{videos}.mp4', f'assets/148ai-cfposter-{videos}.jpg'
            files[path], files[still] = customer_envelope(path, out), customer_envelope(still, poster)
            entry.update(path=path, poster=still, width=width, height=height)
            used += len(out) + len(poster)
        entries.append(entry)
    return Carried(files, entries)


def install(engine, *, prompt: str, store, project_id, account_id, applicable: bool = True) -> str:
    """Called last by the worker's gate install. Flag off, a game, or no chosen file: nothing changes."""
    if not allowed(account_id) or not applicable or store is None or not project_id:
        return prompt
    carried = collect(FileStore(store, account_id=account_id, project_id=project_id))
    if carried is None:
        return prompt
    core = getattr(engine, 'core', engine)
    core.repository_transform = Transform(getattr(core, 'repository_transform', None), carried)
    core.executor = FilesExecutor(core.executor, carried)
    _LOG.info('CUSTOMER_FILES files=%s chars=%s', len(carried.files), sum(map(len, carried.files.values())))
    return prompt + '\n\n' + PROMPT
