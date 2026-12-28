"""The customer's PDF and video (owner, 2026-12-28): the upload routes of the real app, the real cleaning, the real
object store class. docs/design/customer-files.md."""
import json
import io
import os
import time
import uuid
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

import omni_prod.customer_files as CF
from omni_prod import investor_app as IA
from omni_prod import pricing
from omni_prod.customer_files import FileError, FileStore
from omni_prod.customer_files import pdf as P
from omni_prod.customer_files import site as S
from omni_prod.customer_files import video as V
from omni_prod.customer_files import video as V
from tests.customer_files_support import bucket, pdf, video


@pytest.fixture()
def app(monkeypatch):
    """Two real accounts of the app, one project each; the first is the owner's; a part is 700 bytes."""
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'owner')
    monkeypatch.setattr(CF, 'PART_BYTES', 700)
    store = bucket()
    monkeypatch.setattr(IA._v28.engine.workspace, 'storage', store, raising=False)
    client = TestClient(IA.app)
    people = []
    for n in range(2):
        made = client.post('/api/v28/auth/register', json={'email': f'cf{n}-{os.urandom(6).hex()}@example.com',
                                                             'password': f'Cf-{uuid.uuid4().hex}!'})
        assert made.status_code == 200, made.text
        head = {'Authorization': 'Bearer ' + made.json()['token']}
        me = client.get('/api/v28/me', headers=head).json()
        project = client.post('/api/v28/projects', headers=head, json={'title': f'site {n}'})
        assert project.status_code == 200, project.text
        body = project.json()
        pid = body.get('id') or body.get('project', body).get('id') or body.get('project_id')
        client.cookies.clear()
        people.append(SimpleNamespace(head=head, id=me['id'], project=pid,
                                      url=f'/api/v28/projects/{pid}/files'))
    monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', people[0].id)
    return SimpleNamespace(client=client, store=store, owner=people[0], other=people[1])


def send(app, data, name='menu.pdf', who=None):
    who = who or app.owner
    started = app.client.post(who.url, headers=who.head, json={'name': name, 'size': len(data)})
    if started.status_code != 200:
        return started
    fid, part = started.json()['id'], started.json()['part_bytes']
    for n in range(started.json()['parts']):
        sent = app.client.put(f'{who.url}/{fid}/parts/{n}', headers=who.head, content=data[n * part:(n + 1) * part])
        if sent.status_code != 200:
            return sent
    return app.client.post(f'{who.url}/{fid}/complete', headers=who.head)


def keys(app):
    return sorted(app.store.client.objects)


# ---- the flag ----

def test_off_every_route_is_404_and_nothing_is_stored(app, monkeypatch):
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'off')
    assert send(app, pdf()).status_code == 404
    assert app.client.get(app.owner.url, headers=app.owner.head).status_code == 404
    assert 'customer_files' not in app.client.get('/api/v28/me', headers=app.owner.head).json()
    assert keys(app) == []


def test_a_mistyped_flag_is_logged_and_off_for_web_and_worker(app, monkeypatch, caplog):
    monkeypatch.delenv('OMNI_CUSTOMER_FILES', raising=False)
    assert CF.allowed(pricing.OWNER_ACCOUNT_ID) is False
    monkeypatch.setenv('OMNI_CUSTOMER_FILES', 'all')
    assert CF.allowed(app.owner.id) is False and "not 'all'" in caplog.text
    me = app.client.get('/api/v28/me', headers=app.owner.head)
    assert me.status_code == 200 and 'customer_files' not in me.json()
    assert S.install(None, prompt='p', store=app.store, project_id=app.owner.project, account_id=app.owner.id) == 'p'


def test_owner_only(app):
    assert app.client.get('/api/v28/me', headers=app.owner.head).json()['customer_files'] is True
    assert 'customer_files' not in app.client.get('/api/v28/me', headers=app.other.head).json()
    assert send(app, pdf(), who=app.other).status_code == 404


def test_the_worker_host_writes_the_flag_for_the_owner():
    script = open(os.path.join(os.path.dirname(__file__), '..', 'infra', 'worker-host', 'write-env.sh'),
                  encoding='utf-8').read()
    assert 'grep -q \'^OMNI_CUSTOMER_FILES=.\' .env || echo "OMNI_CUSTOMER_FILES=owner" >> .env' in script


# ---- the road of a file ----

def test_a_pdf_arrives_in_parts_is_cleaned_read_and_the_parts_are_gone(app):
    data = pdf()
    assert len(data) > 700
    done = send(app, data)
    assert done.status_code == 200, done.text
    body = done.json()
    assert body['state'] == 'ready' and body['kind'] == 'pdf' and body['ref'] == f'148ai-file:{body["id"]}'
    assert 'Fettuccine Alfredo $12' in body['text'] and body['info'] == {'pages': 1, 'has_text': True, 'notes': [], 'warnings': []}
    assert [k.rsplit('/', 1)[-1] for k in keys(app)] == ['data', 'meta.json']
    assert keys(app)[0].startswith(f'customer-files/{app.owner.id}/{app.owner.project}/cf_')


def test_another_account_cannot_touch_the_file(app, monkeypatch):
    fid = send(app, pdf()).json()['id']
    monkeypatch.setattr(pricing, 'OWNER_ACCOUNT_ID', app.other.id)        # even with the feature on for that account
    before = keys(app)
    for call in (lambda u: app.client.get(u, headers=app.other.head),
                 lambda u: app.client.delete(f'{u}/{fid}', headers=app.other.head),
                 lambda u: app.client.put(f'{u}/{fid}/use', headers=app.other.head, json={'link': True})):
        assert call(app.owner.url).status_code == 403                      # the owner's project is not theirs
    assert app.client.delete(f'{app.other.url}/{fid}', headers=app.other.head).status_code == 404
    assert app.client.put(f'{app.other.url}/{fid}/use', headers=app.other.head, json={'link': True}).status_code == 404
    assert app.client.get(app.other.url, headers=app.other.head).json() == {'files': [], 'site_outdated': None}
    assert keys(app) == before


def test_delete_removes_every_object(app):
    fid = send(app, pdf()).json()['id']
    half = app.client.post(app.owner.url, headers=app.owner.head, json={'name': 'x', 'size': 1500}).json()['id']
    app.client.put(f'{app.owner.url}/{half}/parts/0', headers=app.owner.head, content=(pdf() * 2)[:700])
    for one in (fid, half):                                               # a finished file and a cancelled upload
        assert app.client.delete(f'{app.owner.url}/{one}', headers=app.owner.head).json()['deleted'] is True
    assert keys(app) == []


def test_the_type_is_the_bytes_and_a_refused_file_is_not_kept(app):
    for data, code in ((b'MZ' + b'\0' * 900, 'unsupported_type'), (b'\x1aE\xdf\xa3' + b'\0' * 900, 'webm_not_supported'),
                       (b'%PDF-1.7 broken' + b'\0' * 900, 'unreadable_pdf')):
        got = send(app, data, name='menu.pdf')
        assert got.status_code in (415, 422) and got.json()['detail']['error'] == code, got.text
    assert keys(app) == []                                                # neither the file, its record nor its parts


def test_the_bounds_of_the_road(app, monkeypatch):
    files = FileStore(app.store, account_id='a', project_id='p')
    with pytest.raises(FileError) as big:
        files.start(name='v', size=CF.MAX_UPLOAD['video'] + 1)
    assert big.value.code == 'too_large'
    monkeypatch.setitem(CF.MAX_UPLOAD, 'pdf', 500)
    assert send(app, pdf()).json()['detail']['error'] == 'too_large'
    meta = files.start(name='x', size=900)
    with pytest.raises(FileError) as short:
        files.put_part(meta['id'], 0, b'%PDF-' + b'0' * 10)
    assert short.value.code == 'bad_part'
    over = app.client.put(f'{app.owner.url}/{meta["id"]}/parts/0', headers=app.owner.head, content=b'0' * 701)
    assert over.status_code == 413
    with pytest.raises(FileError) as missing:
        files.complete(meta['id'])
    assert missing.value.code == 'incomplete'
    for _ in range(CF.MAX_FILES - 1):
        files.start(name='x', size=900)
    with pytest.raises(FileError) as many:
        files.start(name='x', size=900)
    assert many.value.code == 'too_many'


# ---- PDF ----

def stored(app, fid):
    return next(v[0] for k, v in app.store.client.objects.items() if k.endswith(f'{fid}/data'))


def test_scripts_and_attached_files_are_not_carried(app):
    raw = pdf(active=True)
    assert b'/JavaScript' in raw and b'/EmbeddedFile' in raw
    out = stored(app, send(app, raw).json()['id'])
    for mark in (b'/JavaScript', b'/EmbeddedFile', b'app.alert', b'MZ payload', b'/OpenAction'):
        assert mark not in out


def test_encrypted_and_too_long_pdfs_are_refused(app):
    locked = send(app, pdf(password='secret'))
    assert locked.status_code == 422 and locked.json()['detail']['error'] == 'encrypted'
    long = send(app, pdf(lines=(), pages=31))
    assert long.json()['detail']['error'] == 'too_many_pages'


def test_a_scan_without_text_is_said_to_be_one(app):
    body = send(app, pdf(lines=())).json()
    assert body['info']['has_text'] is False and body['text'] == ''
    got = app.client.put(f'{app.owner.url}/{body["id"]}/use', headers=app.owner.head, json={'text': 'Pizza $1'})
    assert got.json()['detail']['error'] == 'no_text'


def test_nothing_goes_into_the_site_before_the_customer_says_so(app):
    body = send(app, pdf()).json()
    assert body['use'] == {}
    used = app.client.put(f'{app.owner.url}/{body["id"]}/use', headers=app.owner.head,
                          json={'link': True, 'text': 'Pizza $1\n\n', 'place': '<b>menu</b>'}).json()
    assert used['use'] == {'link': True, 'read': 'Pizza $1'} and used['place'] == 'bmenub'


def test_the_download_link_is_bounded(app, monkeypatch):
    ids = [send(app, pdf()).json()['id'] for _ in range(3)]
    use = lambda fid: app.client.put(f'{app.owner.url}/{fid}/use', headers=app.owner.head, json={'link': True})
    assert use(ids[0]).status_code == 200 and use(ids[1]).status_code == 200
    assert use(ids[2]).json()['detail']['error'] == 'too_many_links'
    monkeypatch.setattr(CF, 'LINK_MAX_BYTES', 100)
    assert use(ids[0]).json()['detail']['error'] == 'link_too_large'


# ---- video ----

def test_the_location_of_a_video_is_removed_and_the_video_still_plays(app, tmp_path):
    raw = video(tmp_path, data_track=True, name='phone.mov')
    assert b'+32.0853' in raw and b'tmcd' in raw
    body = send(app, raw, name='phone.mov').json()
    assert body['kind'] == 'video' and body['info']['seconds'] == 1.0 and body['info']['codec'] == 'avc1'
    out = stored(app, body['id'])
    assert len(out) == len(raw) and b'+32.0853' not in out
    mp4, poster, width, height = V.transcode(out, seconds=1, max_bytes=300_000)       # it decodes, and fits
    assert len(mp4) <= 300_000 and poster[:3] == b'\xff\xd8\xff' and (width, height) == (96, 64)
    assert b'+32.0853' not in mp4 and V.looks_clean_mp4(mp4) and not V.looks_clean_mp4(raw)


def test_the_samples_of_a_data_track_are_zeroed(tmp_path):
    raw = video(tmp_path, data_track=True, name='phone.mov')
    cleaned, _ = V.scrub(raw)
    zeroed = []
    real = V._zero_samples
    V._zero_samples = lambda data, tables, count: zeroed.append(sorted(tables)) or real(data, tables, count)
    try:
        V.scrub(raw)
    finally:
        V._zero_samples = real
    assert len(zeroed) == 1 and b'stsz' in zeroed[0]
    # the track is gone from the file's structure: one track box left, and it is the picture
    assert [bytes(cleaned[b + 8:b + 12]) for k, _, b, _ in V._walk(cleaned, 0, len(cleaned), [0])
            if k == b'hdlr' and bytes(cleaned[b + 4:b + 8]) != b'dhlr'] == [b'vide']


def test_a_video_over_the_length_is_refused(app, tmp_path):
    got = send(app, video(tmp_path, seconds=61, location=False))
    assert got.status_code == 413 and got.json()['detail']['error'] == 'video_too_long'


def test_a_video_with_no_written_length_or_no_picture_is_refused(tmp_path):
    raw = bytearray(video(tmp_path, location=False))
    at = raw.index(b'mvhd') + 4
    raw[at + 16:at + 20] = b'\0\0\0\0'
    with pytest.raises(FileError) as none:
        V.scrub(bytes(raw))
    assert none.value.code == 'video_no_length'
    with pytest.raises(FileError) as cut:
        V.scrub(video(tmp_path, location=False)[:400])
    assert cut.value.code == 'unreadable_video'


def test_one_video_in_a_site_the_last_one_chosen(app, tmp_path):
    ids = [send(app, video(tmp_path), name=f'{n}.mp4').json()['id'] for n in range(2)]
    for fid in ids:
        app.client.put(f'{app.owner.url}/{fid}/use', headers=app.owner.head, json={'show': True})
    listed = app.client.get(app.owner.url, headers=app.owner.head).json()['files']
    assert {f['id']: f['use'] for f in listed} == {ids[0]: {}, ids[1]: {'show': True}}


# ---- a game project is as it was without files ----

class _Briefs:
    def __init__(self, prompt, family=None):
        from omni_prod import discovery as d
        from omni_prod.intake.families import FAMILY_HINT
        brief = d.start(prompt, 'guided')
        if family:                                  # the model's decision, stored when the request arrived
            brief.hints[FAMILY_HINT] = family
        self.row = SimpleNamespace(brief=brief)

    def latest(self, project_id):
        return self.row


@pytest.mark.parametrize('prompt, family, game', [
    ('תבנה לי משחק קראטה עם 3 שלבים', None, True),
    ('Build me a racing game with three levels', None, True),
    ('ابنِ لي لعبة سباق سيارات', 'game', True),
    ('אתר לחנות משחקים לילדים', None, False),
    ('אתר למסעדה איטלקית עם תפריט', None, False),
    ('A website for my electrical appliance store', None, False),
    ('موقع لمطعم فيه قائمة طعام', None, False),
])
def test_a_game_project_takes_no_files(app, monkeypatch, prompt, family, game):
    monkeypatch.setattr(IA, '_brief_repo', lambda: _Briefs(prompt, family))
    monkeypatch.setattr(IA, '_v28_pool', IA._v28_pool or object())
    got = app.client.get(app.owner.url, headers=app.owner.head)
    assert got.status_code == (404 if game else 200), got.text
    if game:
        assert got.json()['detail']['error'] == 'files_for_websites' and keys(app) == []


# ---- the review of da16439ab ----

def test_a_file_over_the_limit_is_said_to_be_too_large_by_the_real_route(app):
    got = app.client.post(app.owner.url, headers=app.owner.head, json={'name': 'phone.mp4', 'size': 48 * 1024 * 1024})
    assert got.status_code == 413 and got.json()['detail']['error'] == 'too_large', got.text
    assert keys(app) == []


def marked_pdf(*, notes=('NEW PRICE 39',), hidden='OLD PRICE 30', attached=False) -> bytes:
    """A menu with a text note, a layer that opens switched off, and (attached) associated files and XMP records."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject,
                               TextStringObject)
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(lines=('Fettuccine $39',)))))
    page = writer.pages[0]
    rect = ArrayObject(NumberObject(n) for n in (20, 100, 200, 130))
    marks = [writer._add_object(DictionaryObject({
        NameObject('/Type'): NameObject('/Annot'), NameObject('/Subtype'): NameObject('/FreeText'),
        NameObject('/Rect'): rect, NameObject('/Contents'): TextStringObject(n),
        NameObject('/T'): TextStringObject('the authors name')})) for n in notes]
    marks.append(writer._add_object(DictionaryObject({
        NameObject('/Type'): NameObject('/Annot'), NameObject('/Subtype'): NameObject('/Link'), NameObject('/Rect'): rect,
        NameObject('/A'): DictionaryObject({NameObject('/S'): NameObject('/URI'),
                                            NameObject('/URI'): TextStringObject('http://tracker.example')})})))
    page[NameObject('/Annots')] = ArrayObject(marks)
    if hidden:
        layer = writer._add_object(DictionaryObject({NameObject('/Type'): NameObject('/OCG'),
                                                     NameObject('/Name'): TextStringObject('old')}))
        page['/Resources'][NameObject('/Properties')] = DictionaryObject({NameObject('/L1'): layer})
        content = DecodedStreamObject()
        content.set_data(page.get_contents().get_data()
                         + f'\n/OC /L1 BDC BT /F1 12 Tf 20 60 Td ({hidden}) Tj ET EMC'.encode())
        page[NameObject('/Contents')] = writer._add_object(content)
        writer._root_object[NameObject('/OCProperties')] = DictionaryObject({
            NameObject('/OCGs'): ArrayObject([layer]),
            NameObject('/D'): DictionaryObject({NameObject('/OFF'): ArrayObject([layer])})})
    if attached:
        def stream(data):
            s = DecodedStreamObject()
            s.set_data(data)
            return writer._add_object(s)
        record = DictionaryObject({NameObject('/Type'): NameObject('/Filespec'), NameObject('/F'): TextStringObject('s.xml'),
                                   NameObject('/EF'): DictionaryObject({NameObject('/F'): stream(b'SECRET-ATTACHED')})})
        xmp = stream(b'<x:xmpmeta>SECRET-XMP</x:xmpmeta>')
        picture = DecodedStreamObject()
        picture.set_data(b'\0' * 3)
        picture.update({NameObject('/Type'): NameObject('/XObject'), NameObject('/Subtype'): NameObject('/Image'),
                        NameObject('/Width'): NumberObject(1), NameObject('/Height'): NumberObject(1),
                        NameObject('/ColorSpace'): NameObject('/DeviceRGB'), NameObject('/BitsPerComponent'): NumberObject(8),
                        NameObject('/Metadata'): xmp, NameObject('/AF'): ArrayObject([writer._add_object(record)])})
        page['/Resources'][NameObject('/XObject')] = DictionaryObject({NameObject('/Im1'): writer._add_object(picture)})
        page[NameObject('/Metadata')] = xmp
        page[NameObject('/AF')] = ArrayObject([writer._add_object(record)])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_associated_files_and_xmp_records_of_pages_and_pictures_are_taken_off(app):
    raw = marked_pdf(attached=True)
    for mark in (b'/AF', b'/EF', b'/Filespec', b'SECRET-ATTACHED', b'SECRET-XMP'):
        assert mark in raw
    out = stored(app, send(app, raw).json()['id'])
    for mark in (b'/AF', b'/EF', b'/Filespec', b'/Metadata', b'SECRET-ATTACHED', b'SECRET-XMP'):
        assert mark not in out, mark
    assert b'/Image' in out


def test_a_note_stays_in_the_file_and_is_said_and_a_hidden_layer_stays_hidden_and_is_not_read(app):
    from pypdf import PdfReader
    body = send(app, marked_pdf()).json()
    assert body['info']['warnings'] == ['notes', 'hidden_layers'] and body['info']['notes'] == ['NEW PRICE 39']
    assert 'Fettuccine $39' in body['text'] and 'OLD PRICE' not in body['text']
    out = stored(app, body['id'])
    reader = PdfReader(io.BytesIO(out))
    mark = [a.get_object() for a in reader.pages[0]['/Annots']]
    assert [(m['/Subtype'], m['/Contents']) for m in mark] == [('/FreeText', 'NEW PRICE 39')]
    assert b'tracker.example' not in out and b'authors name' not in out
    layers = reader.trailer['/Root']['/OCProperties']
    off = layers['/D']['/OFF']
    assert len(off) == 1 and off[0].idnum == reader.pages[0]['/Resources']['/Properties'].raw_get('/L1').idnum


def test_something_active_the_cleaning_did_not_reach_refuses_the_file(app):
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, TextStringObject
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf())))
    writer.pages[0]['/Resources'][NameObject('/Launch')] = DictionaryObject(
        {NameObject('/F'): TextStringObject('calc.exe')})
    out = io.BytesIO()
    writer.write(out)
    got = send(app, out.getvalue())
    assert got.status_code == 422 and got.json()['detail']['error'] == 'active_content', got.text
    assert keys(app) == []


def test_the_parsers_child_has_a_memory_limit(monkeypatch):
    import inspect
    seen = {}
    import resource
    monkeypatch.setattr(resource, 'setrlimit', lambda what, value: seen.__setitem__(what, value))
    monkeypatch.setattr(P, '_work', lambda data: (None, {'error': 'unreadable_pdf'}))
    monkeypatch.setattr(P.Path, 'read_bytes', lambda self: b'')
    P._main('in', 'out')
    assert seen[resource.RLIMIT_AS] == (P.MEMORY_BYTES, P.MEMORY_BYTES) and P.MEMORY_BYTES <= 1 << 30


def test_a_child_that_cannot_run_is_said_logged_and_the_file_is_kept(app, monkeypatch, caplog):
    real = P.subprocess.run

    def broken(cmd, **kw):
        assert kw['env'].get('LD_LIBRARY_PATH') == '/var/lang/lib'
        return real([cmd[0], '-c', 'import sys; sys.exit("libpython is missing")'], capture_output=True)

    monkeypatch.setenv('LD_LIBRARY_PATH', '/var/lang/lib')
    monkeypatch.setattr(P.subprocess, 'run', broken)
    got = send(app, pdf())
    assert got.status_code == 503 and got.json()['detail']['error'] == 'pdf_unavailable', got.text
    assert 'libpython is missing' in caplog.text and any(k.endswith('/meta.json') for k in keys(app))


def test_an_upload_deleted_while_it_is_checked_does_not_come_back(app, monkeypatch):
    real = P.clean

    def meanwhile(data):
        fid = next(k for k in keys(app) if k.endswith('/meta.json')).split('/')[-2]
        app.client.delete(f'{app.owner.url}/{fid}', headers=app.owner.head)
        return real(data)

    monkeypatch.setattr(P, 'clean', meanwhile)
    got = send(app, pdf())
    assert got.status_code == 404, got.text
    assert keys(app) == []


def test_a_part_of_a_finished_file_is_refused(app):
    raw = pdf()
    fid = send(app, raw).json()['id']
    before = dict(app.store.client.objects)
    got = app.client.put(f'{app.owner.url}/{fid}/parts/0', headers=app.owner.head, content=raw[:700])
    assert got.status_code == 409 and got.json()['detail']['error'] == 'already_complete', got.text
    assert app.store.client.objects == before


def test_bytes_that_changed_in_storage_are_not_used(app):
    fid = send(app, pdf()).json()['id']
    files = FileStore(app.store, account_id=app.owner.id, project_id=app.owner.project)
    meta = files.get(fid)
    app.store.put_bytes(files._key(fid, 'data'), b'%PDF-1.7 other')
    with pytest.raises(FileError) as changed:
        files.read(meta)
    assert changed.value.code == 'integrity'


def test_the_location_tables_cannot_cost_more_than_the_file(tmp_path):
    data = bytearray(64)
    struct = __import__('struct')
    tables = {b'stsz': (0, 20), b'stco': (20, 40), b'stsc': (40, 64)}
    struct.pack_into('>II', data, 4, 64, 10)          # ten samples of 64 bytes
    struct.pack_into('>I', data, 24, 2)               # two chunks
    struct.pack_into('>II', data, 28, 0, 0)
    struct.pack_into('>I', data, 44, 1)
    struct.pack_into('>III', data, 48, 1, 1, 1)
    with pytest.raises(FileError):
        V._zero_samples(data, tables, [0])
    data = bytearray(64)                              # one chunk of one sample: allowed alone
    struct.pack_into('>II', data, 4, 40, 1)
    struct.pack_into('>I', data, 24, 1)
    struct.pack_into('>I', data, 44, 1)
    struct.pack_into('>III', data, 48, 1, 1, 1)
    count = [0]
    V._zero_samples(data[:], tables, count)
    with pytest.raises(FileError):                    # a second track naming the same bytes: one budget for the file
        V._zero_samples(data[:], tables, count)


def acting_note_pdf() -> bytes:
    """A visible note that also opens an address when pressed, and a layer named through a membership that is off."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, TextStringObject
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(marked_pdf())))
    page = writer.pages[0]
    note = page['/Annots'][0].get_object()
    note[NameObject('/A')] = DictionaryObject({NameObject('/S'): NameObject('/URI'),
                                               NameObject('/URI'): TextStringObject('http://acting.example')})
    layer = page['/Resources']['/Properties'].raw_get('/L1')
    member = writer._add_object(DictionaryObject({NameObject('/Type'): NameObject('/OCMD'),
                                                  NameObject('/OCGs'): ArrayObject([layer])}))
    page['/Resources']['/Properties'][NameObject('/L1')] = member
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_kept_note_does_nothing_when_pressed_and_a_layer_named_through_its_membership_is_hidden(app):
    body = send(app, acting_note_pdf()).json()
    assert 'Fettuccine $39' in body['text'] and 'OLD PRICE' not in body['text'], body
    from pypdf import PdfReader
    kept = [a.get_object() for a in PdfReader(io.BytesIO(stored(app, body['id']))).pages[0]['/Annots']]
    assert kept and not any('/A' in mark for mark in kept), kept


def layered_form_pdf() -> bytes:
    """A page that draws a form, and inside the form a layer that opens switched off."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject, TextStringObject
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf(lines=('Fettuccine $39',)))))
    page = writer.pages[0]
    layer = writer._add_object(DictionaryObject({NameObject('/Type'): NameObject('/OCG'),
                                                 NameObject('/Name'): TextStringObject('old')}))
    form = DecodedStreamObject()
    form.set_data(b'BT /F1 12 Tf 20 100 Td (SHOWN INSIDE) Tj ET /OC /L1 BDC BT /F1 12 Tf 20 60 Td (OLD PRICE 30) Tj ET EMC')
    form.update({NameObject('/Type'): NameObject('/XObject'), NameObject('/Subtype'): NameObject('/Form'),
                 NameObject('/BBox'): ArrayObject(NumberObject(n) for n in (0, 0, 300, 400)),
                 NameObject('/Resources'): DictionaryObject({
                     NameObject('/Font'): page['/Resources'].raw_get('/Font'),
                     NameObject('/Properties'): DictionaryObject({NameObject('/L1'): layer})})})
    page['/Resources'][NameObject('/XObject')] = DictionaryObject({NameObject('/Fm1'): writer._add_object(form)})
    content = DecodedStreamObject()
    content.set_data(page.get_contents().get_data() + b'\n/Fm1 Do')
    page[NameObject('/Contents')] = writer._add_object(content)
    writer._root_object[NameObject('/OCProperties')] = DictionaryObject({
        NameObject('/OCGs'): ArrayObject([layer]),
        NameObject('/D'): DictionaryObject({NameObject('/OFF'): ArrayObject([layer])})})
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def test_a_hidden_layer_inside_a_form_is_not_read(app):
    body = send(app, layered_form_pdf()).json()
    assert 'SHOWN INSIDE' in body['text'] and 'Fettuccine $39' in body['text'] and 'OLD PRICE' not in body['text'], body


def test_nothing_the_parser_says_about_a_files_content_reaches_a_log():
    import subprocess
    import sys
    quiet = subprocess.run([sys.executable, '-c',
                            'from omni_prod.customer_files import pdf as P; P._quiet(); import logging, warnings; '
                            "logging.getLogger('pypdf').error('MENU-SECRET'); warnings.warn('MENU-SECRET')"],
                           capture_output=True, timeout=60)
    assert quiet.returncode == 0 and b'MENU-SECRET' not in quiet.stderr, quiet.stderr
    assert "if __name__ == '__main__':\n    _quiet()" in open(P.__file__, encoding='utf-8').read()


def test_ffmpeg_runs_with_a_memory_limit(tmp_path, monkeypatch):
    import resource
    import subprocess
    raw = video(tmp_path, location=False)
    limits, real = [], subprocess.run

    def run(cmd, **kw):
        with monkeypatch.context() as m:
            m.setattr(resource, 'setrlimit', lambda what, value: limits.append((what, value)))
            (kw.pop('preexec_fn', None) or (lambda: None))()
        return real(cmd, **kw)

    monkeypatch.setattr(V.subprocess, 'run', run)
    V.transcode(raw, seconds=1, max_bytes=500_000)
    assert limits and set(limits) == {(resource.RLIMIT_AS, (V.MEMORY_BYTES, V.MEMORY_BYTES))}
    assert V.MEMORY_BYTES <= 4 << 30


def box(kind: bytes, body: bytes = b'') -> bytes:
    return (8 + len(body)).to_bytes(4, 'big') + kind + body


@pytest.mark.parametrize('inside', [b'', b'\x00', b'\x01\x00\x00\x00'], ids=['empty', 'version', 'long'])
def test_a_malformed_video_is_refused_not_a_server_error(app, inside):
    raw = box(b'ftyp', b'isom' + b'\0' * 4) + box(b'moov', box(b'mvhd', inside))   # a box that says less than it must
    got = send(app, raw, name='clip.mp4')
    assert got.status_code == 422 and got.json()['detail']['error'] == 'unreadable_video', got.text


def test_a_picture_larger_than_4k_is_refused_before_ffmpeg(app, tmp_path, monkeypatch):
    raw = bytearray(video(tmp_path))
    at = raw.index(b'avc1', raw.index(b'stsd')) - 4
    raw[at + 32:at + 36] = (8192).to_bytes(2, 'big') * 2
    with pytest.raises(FileError) as big:
        V.scrub(bytes(raw))
    assert big.value.code == 'video_too_large_picture'
    with pytest.raises(FileError):                       # and the decoder itself is told the same limit
        monkeypatch.setattr(V, 'MAX_PIXELS', 100)
        V.transcode(video(tmp_path), seconds=1, max_bytes=500_000)


def test_every_priced_line_is_one_row_and_a_long_line_costs_nothing():
    rows = S._rows('Pizza ... 120/32 ₪\nכנפיים 45 ש"ח\n₪ 39\nOpen 12:00-23:00')
    assert '<span>Pizza</span><bdi>120/32 ₪</bdi>' in rows and '<span>כנפיים</span><bdi>45 ש&quot;ח</bdi>' in rows
    assert '<p>₪ 39</p>' in rows and '<p>Open 12:00-23:00</p>' in rows
    started = time.time()
    S._rows(('a ' * 3000) + '\n' + ('1' * 6000) + '\n' + ('. ' * 3000) + '1')
    assert time.time() - started < 1
