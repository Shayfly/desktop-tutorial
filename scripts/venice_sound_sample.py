#!/usr/bin/env python3
"""Sounds and music of one game (a hero, soldiers, a boss) from Sonilo through Venice, for the owner to hear before anything is connected.
Run by hand only, by .github/workflows/venice-sound-sample.yml. No build calls this.

Sonilo only (the owner 2026-12-27: what may be used commercially): Venice's model pages call both models "licensed, commercial-use-safe". Venice's
own terms (2026-11-15) are not clear: 7.1 says personal, non-commercial use, 7.3 allows products for others. Hearing a sample settles neither.

Everything is quoted by Venice before the first paid request; over 1 USD means no paid request at all. A paid request is sent once and never again,
whatever its answer. The files, sample.json and index.html go to VENICE_SOUND_SAMPLE_DIR as soon as each exists. Exit 0 only when all were made."""
from __future__ import annotations

import base64
import html
import json
import os
import pathlib
import sys
import time
from decimal import Decimal, InvalidOperation
from http.client import HTTPException
from urllib import error, request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from omni_prod.secret_redaction import redact  # noqa: E402
from scripts.google_video_sample import ANOTHER, earlier_runs  # noqa: E402

BASE = 'https://api.venice.ai/api/v1'
KEY = 'VENICE_API_KEY1'
CAP_USD = Decimal('1')
CONFIRM = 'SPEND UP TO 1 USD'
WORKFLOW = 'venice-sound-sample.yml'
PAID_STEP = 'PAID: the sounds and the music of one game'        # the step's name in the workflow; earlier_runs reads it
EFFECT, MUSIC = 'sonilo-v1-1-sound-effects', 'sonilo-v1-1-music'
WAIT_S, POLL_S, MAX_BYTES = 900, 5, 20_000_000
TAIL = ', video game sound effect, clean, no music, no words'
SAME = ', instrumental, no vocals, the same energy from start to end, no intro and no fade'
# name: (title, model, seconds, prompt)
PIECES = {
    'jump': ('קפיצה', EFFECT, 1, 'One quick light jump whoosh' + TAIL),
    'punch': ('אגרוף', EFFECT, 1, 'One hard punch landing on a body, a deep thud with a crisp snap' + TAIL),
    'kick': ('בעיטה', EFFECT, 1, 'One fast kick whoosh ending in a heavy impact' + TAIL),
    'soldier-hit': ('חייל נפגע', EFFECT, 2, 'A soldier in armour is hit, a short grunt and a metal clank' + TAIL),
    'march': ('צעדי חיילים', EFFECT, 4, 'A small squad of soldiers marching on stone, boots and armour' + TAIL),
    'boss-enters': ('כניסת הבוס', EFFECT, 4, 'A giant boss enters, a deep monstrous roar and a ground-shaking stomp' + TAIL),
    'coin': ('איסוף מטבע', EFFECT, 1, 'One bright coin pickup chime' + TAIL),
    'victory': ('ניצחון בשלב', EFFECT, 4, 'A crowd cheers and claps after a victory' + TAIL),
    'music-menu': ('מסך פתיחה', MUSIC, 45, 'Title screen music for an action game: an inviting heroic orchestral theme, light drums, 100 BPM' + SAME),
    'music-level': ('מוזיקת שלב', MUSIC, 45, 'Action music for a video game level: heroic orchestra with modern drums, a strong melody, 120 BPM' + SAME),
    'music-boss': ('קרב בוס', MUSIC, 45, 'Boss battle music for an action game: heavy, fast and dangerous, low brass, pounding drums, 140 BPM' + SAME),
}
EXTENSIONS = {'audio/mpeg': 'mp3', 'audio/mp3': 'mp3', 'audio/wav': 'wav', 'audio/x-wav': 'wav', 'audio/flac': 'flac',
              'audio/mp4': 'm4a', 'audio/m4a': 'm4a', 'audio/x-m4a': 'm4a', 'audio/aac': 'aac'}


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, *_args):          # the key never follows a redirect to another host; the 3xx comes back as an error
        return None


def page(report, folder) -> str:
    """One file that opens on a phone with no server. Music repeats; effects play over it, as in a game."""
    def data(f):
        return f'data:{f["type"]};base64,' + base64.b64encode((folder / f['file']).read_bytes()).decode()
    made = {f['name']: f for f in report['files']}
    music = ''.join(f'<section><h3>{html.escape(PIECES[n][0])}</h3><audio controls loop preload="none" src="{data(f)}"></audio></section>'
                    for n, f in made.items() if PIECES[n][1] == MUSIC)
    effects = ''.join(f'<div><button>{html.escape(PIECES[n][0])}</button><audio controls preload="none" src="{data(f)}"></audio></div>' for n, f in made.items() if PIECES[n][1] == EFFECT)
    failed = ''.join(f'<li>{html.escape(PIECES[f["name"]][0])}: {html.escape(f["reason"])}</li>' for f in report['failed'])
    return ('<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>צלילים ומוזיקה למשחק</title>'
            '<style>body{font-family:sans-serif;margin:16px;background:#fff;color:#111}audio{width:100%}#fx{display:grid;grid-template-columns:1fr 1fr;gap:8px}'
            'button{font:inherit;min-height:56px;width:100%}</style><h1>צלילים ומוזיקה למשחק</h1><p>הפעילו מוזיקה, ואז לחצו על צליל כדי לשמוע אותו מעליה.</p>'
            f'<h2>מוזיקה</h2>{music}<h2>צלילים</h2><div id="fx">{effects}</div>' + (f'<h2>לא נוצר</h2><ul>{failed}</ul>' if failed else '') +
            f'<p>הצעת מחיר של Venice: {report["sent_quoted_usd"]}$</p>'
            '<script>document.querySelectorAll("button").forEach(function(b){b.onclick=function(){var a=b.nextElementSibling;a.currentTime=0;a.play()}});'
            'var m=document.querySelectorAll("section audio");m.forEach(function(a){a.onplay=function(){m.forEach(function(o){if(o!==a)o.pause()})}})</script></html>')


def run(env, *, urlopen=request.build_opener(NoRedirect).open, sleep=time.sleep, clock=time.monotonic, out=print, github=request.urlopen, check=False) -> int:
    """`check`: every refusal and the prices, then stop before the first paid request (the workflow's step before the paid one)."""
    if (env.get('VENICE_SOUND_SAMPLE_CONFIRM') or '').strip() != CONFIRM:
        raise SystemExit(f'REFUSED: the confirmation text is {CONFIRM!r}; nothing was bought')
    if env.get('GITHUB_RUN_ATTEMPT', '1') != '1':
        raise SystemExit('REFUSED: a re-run would pay again; start a new run on purpose; nothing was bought')
    key = str(env.get(KEY) or '').strip()
    if not key:
        raise SystemExit(f'REFUSED: {KEY} is not set; nothing was bought')
    if (env.get('VENICE_SOUND_SAMPLE_ANOTHER_RUN') or '').strip() != ANOTHER and earlier_runs(env, github, workflow=WORKFLOW, paid_step=PAID_STEP):
        raise SystemExit(f'REFUSED: the sample already ran once; another run needs the owner and the text {ANOTHER!r}; nothing was bought')

    def clean(text):          # one line: a line end in Venice's text could start a workflow command
        return ' '.join(redact(str(text).replace(key, '[KEY]')).split())[:300]

    def call(path, body):
        req = request.Request(BASE + path, data=json.dumps(body).encode(), method='POST',
                              headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json', 'User-Agent': '148ai-sample/1'})
        try:
            with urlopen(req, timeout=120) as r:
                raw, length = r.read(MAX_BYTES + 1), r.headers.get('Content-Length')
                if length and len(raw) < min(int(length), MAX_BYTES + 1):
                    raise HTTPException(f'the answer was cut: {len(raw)} of {length} bytes')
                return r.status, (r.headers.get('Content-Type') or '').split(';')[0].strip().lower(), raw
        except error.HTTPError as exc:
            return exc.code, 'application/json', exc.read(2000)

    quotes = {}
    for name, (_title, model, seconds, _prompt) in PIECES.items():
        try:
            status, _type, raw = call('/audio/quote', {'model': model, 'duration_seconds': seconds})
            usd = Decimal(str(json.loads(raw)['quote'])) if status == 200 else None
        except (OSError, HTTPException, ValueError, KeyError, TypeError, InvalidOperation) as exc:
            raise SystemExit(f'REFUSED: no price for {name} ({type(exc).__name__}); nothing was bought') from None
        if usd is None or not usd.is_finite() or usd <= 0:
            raise SystemExit(f'REFUSED: no price for {name} (HTTP {status} {clean(raw.decode(errors="replace"))}); nothing was bought')
        quotes[name] = usd
    planned = sum(quotes.values(), Decimal('0'))
    out(f'planned: {len(PIECES)} pieces, {planned} USD quoted by Venice, cap {CAP_USD} USD')
    if planned > CAP_USD:
        raise SystemExit(f'REFUSED: {planned} USD is over the {CAP_USD} USD cap; nothing was bought')
    if check:
        return 0

    folder = pathlib.Path(env.get('VENICE_SOUND_SAMPLE_DIR') or 'venice-sound-sample')
    folder.mkdir(parents=True, exist_ok=True)
    report = {'planned_usd': str(planned), 'sent_quoted_usd': '0', 'cap_usd': str(CAP_USD), 'files': [], 'failed': [],
              'pieces': {n: {'model': p[1], 'seconds': p[2], 'prompt': p[3], 'quoted_usd': str(quotes[n])} for n, p in PIECES.items()}}

    def save():
        (folder / 'sample.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
        (folder / 'index.html').write_text(page(report, folder), encoding='utf-8')

    def fail(name, reason):
        report['failed'].append({'name': name, 'reason': clean(reason)})
        out(f'FAILED {name}: {clean(reason)}')
        save()
    waiting = {}
    for name, (_title, model, seconds, prompt) in PIECES.items():
        report['sent_quoted_usd'] = str(Decimal(report['sent_quoted_usd']) + quotes[name])          # counted before it is sent: an answer that is lost may have been paid for
        try:
            status, _type, raw = call('/audio/queue', {'model': model, 'prompt': prompt, 'duration_seconds': seconds})          # ONCE
            if status != 200:
                raise ValueError(f'HTTP {status} {raw.decode(errors="replace")}')
            waiting[name] = str(json.loads(raw)['queue_id'])
            report['pieces'][name]['queue_id'] = waiting[name]
            save()          # at once: the id is what a paid piece is collected with
        except (OSError, HTTPException, ValueError, KeyError, TypeError) as exc:
            fail(name, f'not queued, and not sent again: {type(exc).__name__} {exc}')
    save()
    end = clock() + WAIT_S
    while waiting and clock() < end:
        for name in list(waiting):
            try:
                status, kind, raw = call('/audio/retrieve', {'model': PIECES[name][1], 'queue_id': waiting[name]})
            except (OSError, HTTPException):
                continue          # reading a status costs nothing: asked again until the time ends
            if status == 200 and kind != 'application/json' and 0 < len(raw) <= MAX_BYTES:          # it is paid for: kept whatever its type is called
                file = f'{name}.{EXTENSIONS.get(kind, "bin")}'
                (folder / file).write_bytes(raw)
                report['files'].append({'name': name, 'file': file, 'type': kind or 'application/octet-stream', 'bytes': len(raw)})
                out(f'made {name}: {len(raw)} bytes')
                save()
            elif status == 200 and kind == 'application/json' and b'PROCESSING' in raw or status == 429 or status >= 500:
                continue
            else:
                fail(name, f'HTTP {status} {kind} {raw[:300].decode(errors="replace") if kind == "application/json" else f"{len(raw)} bytes"}')
            del waiting[name]
        if waiting:
            sleep(POLL_S)
    for name, queue_id in waiting.items():
        fail(name, f'not ready after {WAIT_S} seconds; it may have been paid for (queue_id {queue_id})')
    out(f'{len(report["files"])} of {len(PIECES)} made, {report["sent_quoted_usd"]} USD of quotes sent')
    return 0 if len(report['files']) == len(PIECES) else 1


if __name__ == '__main__':
    raise SystemExit(run(os.environ, check='--check' in sys.argv[1:]))
