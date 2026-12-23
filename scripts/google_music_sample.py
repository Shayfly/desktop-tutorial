#!/usr/bin/env python3
"""The first sample of Google's music for games: the five pieces of one game (title, play, boss, victory, defeat) and one piece of single
sounds (hit, jump, point, crowd), so the owner can hear them before anything is turned on. Run by hand only, by
.github/workflows/google-music-sample.yml.

It runs the REAL code of a game build: omni_prod/game_music, the music provider and the one-cap journal, here with a hard cap of 1 USD.
Everything is quoted before the first call; over the cap means no call at all. A piece that failed is reported and never bought again.
Each piece is kept twice: the WAV as Google made it, and the small MP3 a game would carry. The files, sample.json and index.html (a page that
plays both) go to GOOGLE_MUSIC_SAMPLE_DIR as soon as each exists. Exit 0 only when all were made.

One start = at most 1 USD in quotes; a re-run is refused, and a second run needs its own text (`another_run`: PAY AGAIN). The price stands in
Google's notebook and was not read on its price page: the cap is of quotes, not of the bill."""
from __future__ import annotations

import base64
import html
import json
import os
import pathlib
import shutil
import sys
import time
from decimal import Decimal
from urllib import request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from omni_prod import game_audio as A  # noqa: E402
from omni_prod import game_music as M  # noqa: E402
from omni_prod import game_video as GV  # noqa: E402
from omni_prod.capabilities import CapabilityRequirement  # noqa: E402
from omni_prod.memory_adapters import MemoryArtifactStore  # noqa: E402
from omni_prod.providers.google_music import CAPABILITY, probe_wav  # noqa: E402
from omni_prod.providers.image_provider import MemorySubmissionJournal  # noqa: E402
from omni_prod.secret_redaction import redact  # noqa: E402
from scripts.google_video_sample import ANOTHER, FREE_PAUSE_SECONDS, FREE_TRIES, FREE_UNTIL_SECONDS, earlier_runs  # noqa: E402

CAP_USD = Decimal('1')
BUILD = 'google-music-sample'
CONFIRM = 'SPEND UP TO 1 USD'
WORKFLOW = 'google-music-sample.yml'
PAID_STEP = 'PAID: five pieces of music and one of single sounds'        # the step's name in the workflow; earlier_runs reads it
BRIEF = M.Brief('orchestral', 'heroic', 'D minor', 120)
SOUNDS = 'sounds'
SOUNDS_PROMPT = ('Four single sound effects for a video game, one after another, with two full seconds of complete silence between them. No melody, no rhythm, no '
                 'background. [0:00 - 0:01] One hard, dry punch hit. [0:03 - 0:04] One quick springy jump sound, rising. [0:06 - 0:07] One bright coin chime for a '
                 'point. [0:09 - 0:12] A stadium crowd cheer without words. [0:12 - 0:45] Silence.')
TITLES = {'menu': 'מסך פתיחה', 'play': 'משחק', 'boss': 'בוס', 'win': 'ניצחון', 'lose': 'הפסד', SOUNDS: 'צלילים בודדים'}
PROMPTS = {**{role: M.description(role, BRIEF) for role in M.ROLES}, SOUNDS: SOUNDS_PROMPT}


def is_whole(data: bytes) -> bool:
    try:
        return bool(probe_wav(data))
    except ValueError:
        return False


def make(band, role) -> tuple[bytes, float, str, list]:
    """(the WAV, its seconds, Google's id, the game's sounds)."""
    if role != SOUNDS:
        piece = M.make_piece(band, role=role, brief=BRIEF)
        return piece.original, piece.original_seconds, piece.request_id, [piece.sound]
    wav, seconds, _quoted, request_id, _reused = M.buy(band, role=role, prompt=SOUNDS_PROMPT)
    return wav, seconds, request_id, M.cut(role, wav, A.split_sounds)


def page(report, folder) -> str:
    """Opens from the folder with no server. The small file plays as in a game: decoded in the page and repeated between its two loop points."""
    rows = []
    for r in report['files']:
        buttons = ''.join(f'<button data-i="{i}" data-from="{"" if s["loop_start"] is None else s["loop_start"]}" data-to="{s["loop_end"] or ""}" '
                          f'data-mp3="{base64.b64encode((folder / s["file"]).read_bytes()).decode()}">נגן כמו במשחק{" (לולאה)" if s["loop_end"] else ""}: {s["seconds"]} שניות, '
                          f'{s["bytes"] // 1024} KB</button>' for i, s in enumerate(r['game']))
        original = f'<audio controls preload="none" src="{r["original"]}"></audio>' if r['original'].endswith('.wav') else f'<a href="{r["original"]}">{r["original"]}</a>'
        rows.append(f'<section><h2>{html.escape(TITLES[r["name"]])}</h2><p>מקור של גוגל:</p>{original}<p>{html.escape(r["note"])}</p>{buttons}</section>')
    failed = ''.join(f'<li>{html.escape(TITLES[f["name"]])}: {html.escape(f["reason"])}</li>' for f in report['failed'])
    return ('<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>דוגמת מוזיקה ראשונה</title>'
            '<style>body{font-family:sans-serif;margin:16px;background:#fff;color:#111}section{border-top:1px solid #ccc;padding:8px 0}audio{width:100%}'
            'button{font:inherit;min-height:48px;margin:4px 0;padding:0 16px;display:block}</style>'
            f'<h1>דוגמת מוזיקה ראשונה</h1><p>הצעת מחיר: {report["spent_quoted_usd"]}$ (המחיר לא מאומת: לא נקרא בדף המחירים של גוגל)</p><button id="stop">עצור</button>{"".join(rows)}'
            + (f'<h2>לא נוצר</h2><ul>{failed}</ul>' if failed else '') +
            '<script>var c,s;function stop(){if(s){s.stop();s=null}}document.getElementById("stop").onclick=stop;'
            'document.querySelectorAll("button[data-mp3]").forEach(function(b){b.onclick=function(){c=c||new (window.AudioContext||window.webkitAudioContext)();c.resume();stop();'
            'var t=atob(b.dataset.mp3),a=new Uint8Array(t.length);for(var i=0;i<t.length;i++)a[i]=t.charCodeAt(i);'
            'c.decodeAudioData(a.buffer,function(d){stop();s=c.createBufferSource();s.buffer=d;s.connect(c.destination);var f=+b.dataset.from||0;'
            'if(b.dataset.to){s.loop=true;s.loopStart=f;s.loopEnd=+b.dataset.to}s.start(0,f)},function(){b.textContent+=" - לא נפתח"})}})</script></html>')


def run(env, *, urlopen=None, sleep=time.sleep, out=print, github=request.urlopen, check=False) -> int:
    """`check`: every refusal, then stop before the first call (the workflow's step before the paid one)."""
    # a phone adds a space after a word: spaces around the two texts do not matter, everything else is exact
    if (env.get('GOOGLE_MUSIC_SAMPLE_CONFIRM') or '').strip() != CONFIRM:
        raise SystemExit(f'REFUSED: the confirmation text is {CONFIRM!r}; no call was made')
    if env.get('GITHUB_RUN_ATTEMPT', '1') != '1':
        raise SystemExit('REFUSED: a re-run would pay again; start a new run on purpose; no call was made')
    if not shutil.which('ffmpeg'):
        raise SystemExit('REFUSED: ffmpeg is not installed; no call was made')
    if (env.get('GOOGLE_MUSIC_SAMPLE_ANOTHER_RUN') or '').strip() != ANOTHER and earlier_runs(env, github, workflow=WORKFLOW, paid_step=PAID_STEP):
        raise SystemExit(f'REFUSED: the sample already ran once; another run needs the owner and the text {ANOTHER!r}; no call was made')
    key = str(env.get('GEMINI_API_KEY', '')).strip()
    if not key:
        raise SystemExit('REFUSED: GEMINI_API_KEY is not set; no call was made')
    # the explicit opt-in of this one process; the worker's own settings are not touched
    cfg = {'GEMINI_API_KEY': env['GEMINI_API_KEY'], 'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_MEDIA_PROVIDER_SONG': 'google_music'}
    inner = MemorySubmissionJournal()
    inner.durable = True            # for this one process: nothing is resumed after it ends
    journal = GV.budget_journal(inner, build_id=BUILD, env=cfg, picture_cap=1, cap_usd=CAP_USD)
    band = M.open_band(BUILD, env=cfg, journal=journal, artifact_store=MemoryArtifactStore(), urlopen=urlopen, sleep=sleep,
                       sample_before_the_licence_word=True)
    planned = sum((band.provider.quote(CapabilityRequirement(f'sample-{r}', CAPABILITY, 'the first music sample', True, constraints={'prompt': p})).maximum_cost_usd
                   for r, p in PROMPTS.items()), Decimal('0'))
    out(f'planned: {len(PROMPTS)} pieces, {planned} USD quoted (NOT VERIFIED / המחיר לא מאומת), cap {CAP_USD} USD of quotes')
    if planned > CAP_USD:
        raise SystemExit(f'REFUSED: {planned} USD is over the {CAP_USD} USD cap; no call was made')
    if check:
        return 0
    began = time.monotonic()

    def clean(text):
        return ' '.join(redact(str(text).replace(key, '[KEY]')).split())       # one line: a line end in Google's text could start a workflow command
    folder = pathlib.Path(env.get('GOOGLE_MUSIC_SAMPLE_DIR') or 'google-music-sample')
    folder.mkdir(parents=True, exist_ok=True)
    report = {'planned_usd': str(planned), 'cap_usd': str(CAP_USD), 'price_verified': False, 'brief': vars(BRIEF), 'prompts': PROMPTS,
              'spent_quoted_usd': '0', 'files': [], 'failed': []}

    def save():
        report['spent_quoted_usd'] = str(journal.spent_usd())
        (folder / 'sample.json').write_text(json.dumps(report, ensure_ascii=False, indent=1).replace(key, '[KEY]'), encoding='utf-8')
        (folder / 'index.html').write_text(page(report, folder).replace(key, '[KEY]'), encoding='utf-8')
    save()
    for role in PROMPTS:
        started, tries, came = time.monotonic(), 0, None
        while True:
            tries += 1
            try:
                wav, seconds, request_id, sounds = make(band, role)
            except GV.VideoError as exc:
                row = journal.find(GV.music_prefix(BUILD) + role)
                request_id, came = row.provider_task_id if row else None, exc.data or came
                whole = came is not None and is_whole(came)
                # with Google's id recorded the piece is paid for, and asking again only receives it; a whole file that cannot be cut will not change
                if request_id and not whole and exc.code in ('unusable', 'timeout') and tries < FREE_TRIES and time.monotonic() - began < FREE_UNTIL_SECONDS:
                    out(f'{role}: {clean(exc)[:200]}; receiving it again, free (try {tries + 1} of {FREE_TRIES})')
                    sleep(FREE_PAUSE_SECONDS * tries)
                    continue
                if came:
                    file = f'{role}-original.{"wav" if whole else "bin"}'
                    (folder / file).write_bytes(came if whole else came.replace(key.encode(), b'[KEY]'))
                    report['files'].append({'name': role, 'original': file, 'note': 'הקובץ הגיע אבל לא נחתך לשימוש במשחק' if whole else 'הקובץ הגיע חתוך או פגום', 'request_id': request_id, 'game': []})
                reason = clean(f'{exc} (request id: {request_id or "none"}, tries: {tries})')[:400]
                report['failed'].append({'name': role, 'reason': reason})
                out(f'::error title=google-music-sample {role}::{reason}')
                save()
                break
            took = round(time.monotonic() - started, 1)
            (folder / f'{role}-original.wav').write_bytes(wav)
            game = []
            for i, s in enumerate(sounds, 1):
                file = f'{role}-game.mp3' if len(sounds) == 1 else f'{role}-game-{i}.mp3'
                (folder / file).write_bytes(s.data)
                game.append({'file': file, 'seconds': s.seconds, 'bytes': len(s.data), 'page_characters': (len(s.data) + 2) // 3 * 4, 'loop_start': s.loop_start,
                             'loop_end': s.loop_end, 'seam': s.seam})
            note = f'{seconds} s, ready after {took} s'
            report['files'].append({'name': role, 'original': f'{role}-original.wav', 'note': note, 'request_id': request_id, 'took_seconds': took, 'game': game})
            out(f'::notice title=google-music-sample {role}::{note}; game: {[(g["seconds"], g["bytes"], g["seam"]) for g in game]}')
            save()
            break
    out(f'::notice title=google-music-sample::{len(report["files"])} pieces, {len(report["failed"])} failed, {report["spent_quoted_usd"]} USD quoted (NOT VERIFIED / המחיר לא מאומת) ({CAPABILITY})')
    return 1 if report['failed'] else 0


if __name__ == '__main__':
    ENV = dict(os.environ)
    if '--check' in sys.argv[1:]:       # this step gets only whether the key is there, never the key
        ENV['GEMINI_API_KEY'] = 'present' if ENV.get('GEMINI_API_KEY_IS_SET') == 'true' else ''
        sys.exit(run(ENV, check=True))
    sys.exit(run(ENV))
