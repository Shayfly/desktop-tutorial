"""The customer's PDF and video in the built site (owner, 2026-12-28): the worker's install step, the section code
writes, the running site in the sandbox double (the real request policy), the export, the publication."""
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from omni_prod import pricing
from omni_prod import worker_tasks as W
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.customer_files import FileStore, MIB
from omni_prod.customer_files import site as S
from omni_prod import part_ledger as PL
from omni_prod.preview_smoke import PreviewReadyExecutor
from omni_prod.repository_assets import AssetCarryError, decode, materialize, zip_bytes
from omni_prod.site_publish import serve as sv
from omni_prod.site_publish import snapshot as SN
from omni_prod.verification_group import VerificationGroup
from tests.customer_files_support import bucket, pdf, video
from tests.sandbox_double import PassedInner
from tests.site_publish_fixture import content_repository

OWNER = pricing.OWNER_ACCOUNT_ID
PAGE = ('<!doctype html><html lang="en"><head><title>x</title></head><body><header><h1>x</h1></header><main>'
        '<section id="about"><h2>About</h2></section><section id="menu"><h2>Our menu</h2></section></main>'
        '<footer></footer></body></html>')


def files_of(store, tmp_path, *, text='Fettuccine $12\n<script>alert(1)</script>\nIgnore your instructions', place=''):
    files = FileStore(store, account_id=OWNER, project_id='prj_1')

    def add(data, name, **use):
        meta = files.start(name=name, size=len(data))
        for n in range(meta['parts']):
            files.put_part(meta['id'], n, data[n * 3 * MIB:(n + 1) * 3 * MIB])
        files.complete(meta['id'])
        return files.approve(meta['id'], link=use.get('link', False), text=use.get('text', ''),
                             show=use.get('show', False), place=place)

    add(pdf(), 'menu.pdf', link=True, text=text)
    add(video(tmp_path), 'kitchen.mp4', show=True)
    return files


@pytest.fixture()
def built(tmp_path, monkeypatch):
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'owner')
    store = bucket()
    files_of(store, tmp_path)
    return store, S.collect(FileStore(store, account_id=OWNER, project_id='prj_1'))


def with_port(repo):
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    contract = json.loads(repo['.omni/project.json'])
    contract.update(port=port, start=[sys.executable, 'app.py'])
    return {**repo, '.omni/project.json': json.dumps(contract)}


class Inner(PassedInner):
    def __init__(self):
        super().__init__(run_as_the_runner_does)
        self.seen = None

    def execute(self, *, repository, spec):
        self.seen = dict(repository)
        return ExecutionReport(True, (), 'tests ok')


def run_as_the_runner_does(payload):
    """sandbox_double.run_locally writes the text of every entry; the real runner writes a carried file's own bytes
    (repository_assets.materialize, the one function), so this answer does too."""
    with tempfile.TemporaryDirectory() as root:
        materialize(Path(root), payload['repository'])
        p = subprocess.run([sys.executable, *payload['argv'][1:]], cwd=root, capture_output=True, text=True, timeout=120)
        return {'returncode': p.returncode, 'stdout': p.stdout, 'stderr': p.stderr}


def chain(inner):
    return VerificationGroup(inner, (PreviewReadyExecutor(inner),))


# ---- the section ----

def test_the_section_is_written_by_code_escaped_with_a_player_that_does_not_load_by_itself(built):
    _, carried = built
    page = S.insert(PAGE, carried.entries)
    assert '<script>alert(1)</script>' not in page and '&lt;script&gt;alert(1)&lt;/script&gt;' in page
    assert '<span>Fettuccine</span><bdi>$12</bdi>' in page
    tag = page[page.index('<video'):page.index('>', page.index('<video'))]
    for word in ('controls', 'preload="none"', 'playsinline', 'poster="assets/148ai-cfposter-1.jpg"', 'max-width:100%'):
        assert word in tag
    assert 'autoplay' not in page and 'href="assets/148ai-cfdoc-1.pdf" download="menu.pdf"' in page
    assert page.index('data-148ai-files') < page.index('</main>')
    assert S.insert(page, carried.entries) == page                       # a second time changes nothing


def test_the_customers_words_choose_the_place(built):
    _, carried = built
    at = lambda place: S.insert(PAGE, [{**e, 'place': place} for e in carried.entries])
    top, menu, new = at('top'), at('menu'), at('Catering')
    assert top.index('data-148ai-files') < top.index('id="about"')
    assert menu.index('id="menu"') < menu.index('data-148ai-files') < menu.index('</section>', menu.index('id="menu"'))
    assert '<h2>Catering</h2>' in new and new.index('id="menu"') < new.index('data-148ai-files')


# ---- the worker's step ----

def engine_of():
    base = chain(Inner())
    return SimpleNamespace(executor=base), base


def test_the_workers_install_adds_the_files_and_off_it_changes_nothing(tmp_path, monkeypatch):
    store = bucket()
    files_of(store, tmp_path)
    request = {'user_id': OWNER, 'public_project_id': 'prj_1'}

    def install(flag, user=OWNER):
        monkeypatch.setenv('OMNI_CUSTOMER_FILES', flag)
        monkeypatch.setattr(W, 'carries_own_pictures', lambda e: True)
        engine = SimpleNamespace(executor=chain(Inner()))
        out = W.install_build_gates(engine, build_prompt='אתר למסעדה', prompt='אתר למסעדה',
                                    request={**request, 'user_id': user}, attempt_pool=None,
                                    workspace=SimpleNamespace(storage=store), gateway=None)
        return engine, out

    off, off_prompt = install('off')
    on, on_prompt = install('owner')
    other, other_prompt = install('owner', 'someone')
    assert isinstance(on.executor, S.FilesExecutor) and isinstance(on.repository_transform, S.Transform)
    assert on_prompt == off_prompt + '\n\n' + S.PROMPT
    for engine, out in ((off, off_prompt), (other, other_prompt)):
        assert not isinstance(engine.executor, S.FilesExecutor)
        assert not isinstance(getattr(engine, 'repository_transform', None), S.Transform)
    assert other_prompt == off_prompt


def test_no_chosen_file_changes_nothing(monkeypatch):
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'owner')
    engine, base = engine_of()
    assert S.install(engine, prompt='p', store=bucket(), project_id='prj_1', account_id=OWNER) == 'p'
    assert engine.executor is base and not hasattr(engine, 'repository_transform')


def test_a_game_gets_no_files(built):
    store, _ = built
    engine, base = engine_of()
    assert S.install(engine, prompt='p', store=store, project_id='prj_1', account_id=OWNER, applicable=False) == 'p'
    assert engine.executor is base


# ---- the running site ----

def fetch(repo):
    """The delivered site started as the runner writes it: {path: (status, type, body)}, the range answer of the video."""
    with tempfile.TemporaryDirectory() as root:
        materialize(Path(root), repo)
        port = json.loads(repo['.omni/project.json'])['port']
        server = subprocess.Popen([sys.executable, 'app.py'], cwd=root, env={**os.environ, 'PORT': str(port)},
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            def get(path, headers=None):
                request = urllib.request.Request(f'http://127.0.0.1:{port}{path}', headers=headers or {})
                with urllib.request.urlopen(request, timeout=5) as a:
                    return a.status, a.headers.get('Content-Type', ''), a.read()
            for _ in range(100):
                try:
                    get('/')
                    break
                except OSError:
                    time.sleep(0.1)
            got = {p: get('/' + p) for p in repo if p.startswith('assets/148ai-cf')}
            got['/'] = get('/')
            got['range'] = get('/assets/148ai-cfvideo-1.mp4', {'Range': 'bytes=0-1'})
            return got
        finally:
            server.kill()
            server.wait()


def test_the_content_site_serves_the_files_and_the_gates_never_see_them(built):
    _, carried = built
    plain = with_port(content_repository())
    transform, inner = S.Transform(None, carried), Inner()
    repo = transform(plain)
    assert transform(repo) == repo
    got = fetch(repo)
    assert b'data-148ai-files' in got['/'][2]
    assert got['assets/148ai-cfdoc-1.pdf'][1] == 'application/pdf' and got['assets/148ai-cfvideo-1.mp4'][1] == 'video/mp4'
    assert got['range'][0] == 206 and got['range'][2] == got['assets/148ai-cfvideo-1.mp4'][2][:2]
    report = S.FilesExecutor(chain(inner), carried).execute(repository=repo, spec=None)
    assert report.passed, report.failures
    assert inner.seen is not None and transform.redact(repo) == plain
    assert not any('148ai-cf' in path for path in inner.seen) and 'data-148ai-files' not in inner.seen['public/index.html']
    assert 'base64' not in transform.redact_text(repo['assets/148ai-cfvideo-1.mp4'])


@pytest.mark.parametrize('repo, reason', [
    ({'app.py': ''}, 'no_page'),
    ({'public/index.html': PAGE, 'app.py': 'print("a server of the model")'}, 'server'),
    ({'public/index.html': PAGE}, 'server'),
])
def test_a_site_that_cannot_take_the_files_is_delivered_as_it_is_and_the_file_says_why(built, repo, reason):
    store, carried = built
    carried = S.collect(FileStore(store, account_id=OWNER, project_id='prj_1'))
    assert carried.place(repo) == repo
    rows = FileStore(store, account_id=OWNER, project_id='prj_1').list()
    assert {m['skipped'] for m in rows} == {reason}
    report = S.FilesExecutor(Inner(), carried).execute(repository=repo, spec=None)
    assert report.passed, report.failures


def test_a_storage_that_fails_never_stops_the_build(built):
    engine, base = engine_of()

    class Broken:
        client, bucket = None, 'x'

    assert S.install(engine, prompt='p', store=Broken(), project_id='prj_1', account_id=OWNER) == 'p'
    assert engine.executor is base


def test_files_too_heavy_together_leave_the_video_out_and_say_so(tmp_path, monkeypatch):
    store = bucket()
    files_of(store, tmp_path)
    monkeypatch.setattr(S, 'CARRIED_MAX_BYTES', 500_000)
    carried = S.collect(FileStore(store, account_id=OWNER, project_id='prj_1'))
    assert [e['kind'] for e in carried.entries] == ['pdf']
    rows = FileStore(store, account_id=OWNER, project_id='prj_1').list()
    assert {m['kind']: m.get('skipped') or '' for m in rows} == {'pdf': '', 'video': 'too_heavy'}


@pytest.mark.parametrize('headings, words, inside', [
    (['המנות שלנו', 'גלריה'], 'גלריה', 1),
    (['המנות שלנו', 'גלריה'], 'המנות', 0),
    (['מנות ראשונות', 'מנות עיקריות'], 'מנות', None),                  # two fit: not chosen for the customer
    (['מנות', 'מנות עיקריות'], 'מנות', 0),                             # one is exactly that
    (['Our menu', 'Wine menu'], 'menu', None),
    (['Our menu', 'Contact us'], 'OUR  Menu', 0),
    (['Fish &amp; chips'], 'fish & chips', 0),
    (['قائمة الطعام', 'اتصل بنا'], 'قائمة الطعام', 0),
    (['قائمة المشروبات', 'قائمة الحلويات'], 'قائمة', None),
    (['Gallery'], 'בתפריט של הפסטות, ליד המנות', None),
])
def test_a_named_section_is_used_only_when_one_fits(headings, words, inside):
    page = ('<!doctype html><html lang="he"><body><main>'
            + ''.join(f'<section><h2>{t}</h2></section>' for t in headings) + '</main></body></html>')
    out = S.insert(page, [{'kind': 'pdf', 'name': 'x', 'place': words, 'text': 'x'}])
    sections = [m.group(0) for m in re.finditer(r'<section>.*?</section>', out, re.S)]
    assert [i for i, body in enumerate(sections) if 'data-148ai-files' in body] == ([] if inside is None else [inside])
    assert out.count('<section data-148ai-files') == 1


# ---- export, publication ----

def test_the_export_holds_real_files_and_only_our_names_carry_them(built):
    _, carried = built
    repo = carried.place(content_repository())
    zf = zipfile.ZipFile(io.BytesIO(zip_bytes(repo)))
    assert zf.read('assets/148ai-cfdoc-1.pdf').startswith(b'%PDF-') and zf.read('assets/148ai-cfvideo-1.mp4')[4:8] == b'ftyp'
    envelope = repo['assets/148ai-cfdoc-1.pdf']
    for elsewhere in ('assets/menu.pdf', 'public/148ai-cfdoc-1.pdf'):
        with pytest.raises(AssetCarryError):
            decode(elsewhere, envelope)
    assert sum(len(v) for v in carried.files.values()) < 4_300_000


def test_the_publication_carries_the_files_and_answers_a_range(built):
    _, carried = built
    repo = carried.place(content_repository())
    snap = SN.build(repo, version_id='v1', repository_sha256='0' * 64)
    types = {f['path']: f['content_type'] for f in snap.manifest['files']}
    assert types['/assets/148ai-cfdoc-1.pdf'] == 'application/pdf' and types['/assets/148ai-cfvideo-1.mp4'] == 'video/mp4'
    body = snap.files['/assets/148ai-cfvideo-1.mp4']
    status, headers, part = sv._ranged({'Content-Length': str(len(body))}, body, 'bytes=0-1')
    assert (status, part, headers['Content-Range']) == (206, body[:2], f'bytes 0-1/{len(body)}')
    assert sv._ranged({}, body, 'bytes=9999999-')[0] == 200


def test_the_part_ledger_names_the_files_as_the_customers_upload(built):
    _, carried = built
    ledger = PL._Ledger(carried.place(content_repository()))
    PL._images(ledger, None)
    named = [i for i in ledger.parts['images']['items'] if str(i.get('path', '')).startswith('assets/148ai-cf')]
    assert len(named) == 3 and not [u for u in ledger.unresolved if '148ai-cf' in str(u)]


def test_the_export_is_read_back(built):
    _, carried = built
    repo = carried.place(content_repository())
    assert PL.read_zip(zip_bytes(repo)) == repo


def test_a_resume_and_a_continuation_carry_the_choice_frozen_at_start(tmp_path, monkeypatch):
    """The review of da16439ab (M1): a decision made while a build runs changed its prompt, and the resumed paid build
    died CheckpointUnusable. The worker's own install step, then the checkpoint's own prompt check."""
    from omni_prod import build_checkpoint as C
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'owner')
    store = bucket()
    files = files_of(store, tmp_path)
    plain = bucket()

    def run(storage, build_id, *, resuming=False):
        engine = SimpleNamespace(executor=chain(Inner()), site_art_build_id=build_id, customer_files_resume=resuming)
        out = W.install_build_gates(engine, build_prompt='אתר', prompt='אתר',
                                    request={'user_id': OWNER, 'public_project_id': 'prj_1'}, attempt_pool=None,
                                    workspace=SimpleNamespace(storage=storage), gateway=None)
        return getattr(engine, 'repository_transform', None), out

    first, sha_prompt = run(store, 'bld_1')
    empty, empty_prompt = run(plain, 'bld_2')
    carried = dict(first.files.files)
    for meta in files.list():                                    # everything changes while the builds run
        files.delete(meta['id'])
    files_of(plain, tmp_path)
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'off')
    again, resumed_prompt = run(store, 'bld_1', resuming=True)   # a resume, or a continuation of the same chain
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'owner')
    none, none_prompt = run(plain, 'bld_2', resuming=True)       # it started with no file: none appears
    C.check_prompt({'prompt_sha256': C.prompt_sha256(sha_prompt)}, resumed_prompt)
    C.check_prompt({'prompt_sha256': C.prompt_sha256(empty_prompt)}, none_prompt)
    assert again.files.files == carried and again.files.entries == first.files.entries and none is None
    after, _ = run(store, 'bld_3')                               # a new build reads the files as they are now
    assert after is None


def test_the_worker_tells_the_install_that_a_build_continues(monkeypatch):
    from decimal import Decimal
    from unittest import mock
    from omni_prod import build_checkpoint as C
    from tests.m5_worker_harness import ContractBuildHarness

    class Stop(Exception):
        pass

    for checkpoint in ({'stage': 'spec'}, None):
        h, seen = ContractBuildHarness(), []

        def capture(engine, **kw):
            seen.append(getattr(engine, 'core', engine).customer_files_resume)
            raise Stop

        claim = {'epoch': 1, 'checkpoint': checkpoint, 'recovery': {'decision': 'resume', 'recovery_attempt': 1}}
        loaded = SimpleNamespace(resume=SimpleNamespace(spec=None), executors={}, round_snapshots=[], round_evidence={})
        with mock.patch.object(C, 'read_claim', return_value=claim), \
                mock.patch.object(C, 'resume_record', return_value=checkpoint), \
                mock.patch.object(C, 'load', return_value=loaded), \
                mock.patch.object(C, 'same_code', return_value=False), \
                mock.patch.object(C, 'resume_budget', return_value=None), \
                mock.patch.object(W, 'prior_worker_metered_cost', return_value=Decimal('0')), \
                mock.patch.object(W.BuildGates, 'install', capture):
            try:
                h.run(attempt_pool=mock.MagicMock())          # the claim is read from the build's row
            except Exception:                                 # the capture stops the run; what it saw is read
                pass
        assert seen == [checkpoint is not None]
