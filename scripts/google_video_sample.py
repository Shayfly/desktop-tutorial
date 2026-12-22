#!/usr/bin/env python3
"""The samples of Google's video for games. `look` (GOOGLE_VIDEO_SAMPLE_LOOK) chooses which: `arcade` is the first one, below, unchanged;
`realistic-3d` is the second (the owner 2026-12-22, after seeing the first: "תלת-ממד ריאליסטי כמו Tekken, תכין לי דוגמה"): a hero, a rival and a
street at night. He starts it himself.

The first sample of Google's video for games (the owner 2026-12-22: a first sample at about 3 USD): one fighter (stand, walk, punch,
hit) and one looping live background, a night market street. Run by hand only, by .github/workflows/google-video-sample.yml.

It runs the REAL code of a game build: the Google picture provider, omni_prod/game_video.make_clip, the video provider and the one-cap
journal, here with a hard cap of 3 USD. Everything is quoted before the first call; over the cap means no call at all. A clip that
failed is reported and never asked again. The files, sample.json and index.html (a page that plays them) go to
GOOGLE_VIDEO_SAMPLE_DIR as soon as each exists. Exit 0 only when all were made.

The journal lives in this process, so ONE start = at most 3 USD, and a second start is a new spend: a re-run is refused, and a second
run needs its own text (`another_run`: PAY AGAIN), because the owner approved one sample. The video prices are not verified against Google (providers/google_video.PRICES): the cap is of quotes, not of the bill.
"""
from __future__ import annotations

import html
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time
from decimal import Decimal
from urllib import request

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from omni_prod import game_video as GV  # noqa: E402
from omni_prod.capabilities import CapabilityRequirement  # noqa: E402
from omni_prod.game_studio_art import art_prefix  # noqa: E402
from omni_prod.memory_adapters import MemoryArtifactStore  # noqa: E402
from omni_prod.provider_contracts import unpriced  # noqa: E402
from omni_prod.providers.google_video import CAPABILITY, OVERHEAD_USD, PRICES  # noqa: E402
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider  # noqa: E402
from omni_prod.secret_redaction import redact  # noqa: E402

CAP_USD = Decimal('3')
BUILD = 'google-video-sample'
CONFIRM = 'SPEND UP TO 3 USD'
ANOTHER = 'PAY AGAIN'
WORKFLOW = 'google-video-sample.yml'
PAID_STEP = 'PAID: one fighter and one background through the real providers'        # the step's name in the workflow; earlier_runs reads it, in old runs too: never rename
FREE_TRIES = 4                  # of receiving a clip that is already paid for; none of them sends a paid request
FREE_PAUSE_SECONDS = 20         # times the number of the try
FREE_UNTIL_SECONDS = 45 * 60    # no new try after this long: the other clips and the upload need the rest of the job
LOOK = 'Polished hand-painted cartoon game art, clean shapes, rich light, an original design that copies no existing character or game.'
PICTURES = {      # name: (ratio, prompt)
    'fighter': ('9:16', f'{LOOK} One full-body karate fighter in a white karate uniform with a red belt, seen from the side facing right, in a relaxed '
                        'fighting stance, feet on one ground line, the whole body inside the picture with room around it. Plain flat pure green (#00FF00) '
                        'background, no shadow, nothing green on the fighter, no text.'),
    'background': ('16:9', f'{LOOK} A side-view stage for a fighting game: a night market street with lit food stalls, steam rising from the pots, a cloth flag on '
                           'a pole, a traffic light, and a few people walking far behind the stalls. An empty flat street floor along the whole bottom third, '
                           'nobody in front, no readable text.'),
}
KEEP = ('The camera is locked and does not move. The fighter stays in the same place, at the same size, facing right, whole body visible. The background stays '
        'plain flat pure green (#00FF00) with no shadow.')
CLIPS = (         # role, picture (first and last frame), seconds, ratio, description
    ('fighter-stand', 'fighter', 4, '9:16', f'The fighter breathes and sways lightly in the stance, the belt ends moving. {KEEP}'),
    ('fighter-walk', 'fighter', 4, '9:16', f'The fighter walks forward on the spot with full natural steps, as on a treadmill. {KEEP}'),
    ('fighter-punch', 'fighter', 3, '9:16', f'The fighter throws one fast, powerful straight punch and returns to the stance. {KEEP}'),
    ('fighter-hit', 'fighter', 3, '9:16', f'The fighter is struck by an unseen blow, recoils with the head and chest, then recovers to the stance. {KEEP}'),
    ('background-loop', 'background', 10, '16:9', 'The street is alive: the flag waves in the wind, the traffic light changes, people walk past in the back, steam '
                                                  'rises from the stalls. The floor in front stays empty. The camera is locked and does not move.'),
)

# The second sample. No name of a game, a character or a company goes to Google: the look is described. What the first sample taught is in
# the texts: the line under the feet of the drawing stayed in every clip, a fist left the picture, another person's hand and blood were added,
# the blows were slow.
REAL = ('Photorealistic real-time 3D render of a modern fighting game of the highest production quality: realistic skin with pores and sweat, real cloth with folds '
        'and seams, defined muscles, individual strands of hair, physically based materials. Cinematic night light: a warm street light from the side and a cold '
        'light from behind that draws the edge of the body. Seen exactly from the side, camera at eye level. An original design that copies no existing '
        'character, game or real person.')
ALONE = ('Only this one character: no other person, no hand, arm or leg of anyone else coming into the picture, no blood, no text. The background is one flat, even, '
         'pure green (#00FF00) to all four edges: no floor, no ground line, no shadow and no reflection on the green, nothing green on the character.')
FRAMED = 'The whole body is in the middle of the wide picture and fills about 80 percent of its height, with wide empty margins on the left and on the right.'
STILL = ('The camera is locked: no pan, no zoom, no cut. The character stays in the middle, at the same size, and no part of the body ever leaves the picture. '
         f'{ALONE}')
FAST = ('Fast, sharp and heavy, at real fighting speed, never in slow motion: a very short wind-up, each blow lands in less than half a second with the weight of the '
        'whole body behind it, and an immediate return to the fighting stance.')
REAL_PICTURES = {
    'hero': ('16:9', f'{REAL} One adult man of about 30, athletic, short dark curly hair and a short beard, a worn dark blue sleeveless jacket over a bare chest, black '
                     'trousers with a copper stripe, hands wrapped in white cloth, black boots. He faces right in a tense fighting stance, both fists up, knees bent. '
                     f'{FRAMED} {ALONE}'),
    'rival': ('16:9', f'{REAL} One adult man of about 45, very large and heavy, shaved head and a grey beard, a dark red leather vest, thick bare arms, grey work trousers, '
                      f'a wide belt, brown boots. He faces left in a low fighting stance, both fists up. {FRAMED} {ALONE}'),
    'street': ('16:9', f'{REAL} The stage of a fight: a city street at night after rain, lit food stalls with steam rising, warm lamps on one side, cold light from '
                       'the far end, a cloth flag, a traffic light, wet asphalt with reflections, a few people far behind the stalls. An empty flat floor along the whole '
                       'bottom third, nobody in front, no readable text.'),
}
REAL_CLIPS = (
    ('hero-stand', 'hero', 3, '16:9', f'The man holds his fighting stance, alive and ready: he breathes, the weight shifts from foot to foot, the fists move a little. {STILL}'),
    ('hero-walk', 'hero', 3, '16:9', f'The man advances in his fighting stance with quick, heavy steps on the spot, as on a treadmill, guard up. {STILL}'),
    ('hero-combo', 'hero', 3, '16:9', f'The man throws one straight punch and at once a spinning kick at head height, hitting only the air. {FAST} {STILL}'),
    ('rival-stand', 'rival', 3, '16:9', f'The man holds his low fighting stance, alive and ready: heavy breathing, shoulders rolling, the fists move a little. {STILL}'),
    ('rival-fall', 'rival', 3, '16:9', 'An unseen, very strong blow hits the man at the start: within half a second his head and chest are thrown back, his feet leave the '
                                       'ground, and he falls hard on his back and stays lying there, in the middle of the picture, whole body visible. Fast, sharp and '
                                       f'heavy, never in slow motion. {STILL}'),
    ('street-loop', 'street', 8, '16:9', 'The street is alive: steam rises from the stalls, the flag waves in the wind, the traffic light changes, the reflections on the wet '
                                         'asphalt shimmer, people walk past far in the back. The floor in front stays empty. The camera is locked and does not move.'),
)
ENDS_ELSEWHERE = ('rival-fall',)         # no last frame: every other clip ends on the picture it began with
SAMPLES = {'realistic-3d': (REAL_PICTURES, REAL_CLIPS), 'arcade': (PICTURES, CLIPS)}


def earlier_runs(env, urlopen=request.urlopen) -> int:
    """How many other runs of this workflow reached the paid step. A run that was refused before it (a typing mistake) is not one: GitHub
    says its paid step was skipped. A run GitHub does not describe that clearly counts, and an answer that cannot be read stops the run:
    the owner approved one sample, so "unknown" is not "none"."""
    base = f'https://api.github.com/repos/{env.get("GITHUB_REPOSITORY")}/actions/'

    def ask(path):
        req = request.Request(base + path, headers={'Authorization': f'Bearer {env["GITHUB_TOKEN"]}', 'Accept': 'application/vnd.github+json', 'User-Agent': '148AI'})
        with urlopen(req, timeout=30) as response:
            return json.loads(response.read())

    def refused_before_paying(run):
        jobs = ask(f'runs/{int(run["id"])}/jobs?filter=all&per_page=100')['jobs']
        return run.get('status') == 'completed' and bool(jobs) and all(
            job.get('conclusion') == 'skipped' or [s.get('conclusion') for s in job.get('steps') or [] if s.get('name') == PAID_STEP] == ['skipped'] for job in jobs)
    try:
        runs = ask(f'workflows/{WORKFLOW}/runs?per_page=100')['workflow_runs']
        return sum(1 for r in runs if str(r['id']) != env['GITHUB_RUN_ID'] and not refused_before_paying(r))
    except Exception as exc:        # noqa: BLE001 -- every way of not knowing ends here
        raise SystemExit(f'REFUSED: the earlier runs could not be read ({type(exc).__name__}); no call was made') from None


def without_green(source: pathlib.Path, target: pathlib.Path) -> None:
    """The movement on a plain light background instead of the green, as an ordinary H.264 MP4 that a phone plays (a phone browser shows
    no see-through MP4). The green is read from the clip's own top left corner: a drawn green is rarely exactly #00FF00."""
    def ffmpeg(*args):
        return subprocess.run(['ffmpeg', '-v', 'error', '-y', *args], check=True, capture_output=True, timeout=180).stdout
    corner = ffmpeg('-i', str(source), '-frames:v', '1', '-vf', 'crop=16:16:0:0,scale=1:1', '-pix_fmt', 'rgb24', '-f', 'rawvideo', '-')
    if len(corner) != 3 or not corner[1] > max(corner[0], corner[2]) + 60:
        raise ValueError(f'the corner of the clip is not green ({corner.hex() or "nothing"})')
    ffmpeg('-i', str(source), '-filter_complex',
           f'[0:v]split[a][b];[a]drawbox=c=0xE6E6E6:t=fill[plain];[b]chromakey=0x{corner.hex()}:0.16:0.06,despill=type=green[figure];'
           '[plain][figure]overlay=shortest=1,format=yuv420p', '-an', '-c:v', 'libx264', '-crf', '18', '-movflags', '+faststart', str(target))


def picture_requirement(name, pictures):
    ratio, prompt = pictures[name]
    return CapabilityRequirement(f'sample-{name}', 'media.image.generate', 'the first video sample', True,
                                 constraints={'prompt': prompt, 'aspect_ratio': ratio})


def plan_usd(images, resolution, pictures, clips) -> Decimal:
    """The quotes of everything this run may ask, before any call. An unknown price stops the run here."""
    total = Decimal('0')
    for name in pictures:
        quote = images.quote(picture_requirement(name, pictures))
        if unpriced(quote.pricing_version):
            raise SystemExit('REFUSED: the picture price is not configured; no call was made')
        total += quote.maximum_cost_usd
    return total + sum((PRICES[resolution].usd_per_second * seconds + OVERHEAD_USD for _r, _p, seconds, _a, _d in clips), Decimal('0'))


def page(report) -> str:
    title = 'דוגמת וידאו ראשונה' if report['look'] == 'arcade' else 'דוגמת וידאו: תלת-ממד ריאליסטי'
    rows = ''.join(
        f'<figure><figcaption>{html.escape(r["name"])}: {html.escape(r.get("note", ""))}</figcaption>'
        + (f'<video src="{r["file"]}" autoplay loop muted controls playsinline></video>' if r['file'].endswith('.mp4') else
           f'<a href="{r["file"]}">{r["file"]}</a>' if r['file'].endswith('.bin') else f'<img src="{r["file"]}" alt="">')
        + '</figure>' for r in report['files'])
    failed = ''.join(f'<li>{html.escape(f["name"])}: {html.escape(f["reason"])}</li>' for f in report['failed'])
    return ('<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>' + title + '</title>'
            '<style>body{font-family:sans-serif;margin:16px;background:#fff;color:#111}figure{margin:0 0 24px}video,img{max-width:100%;max-height:70vh}</style>'
            f'<h1>{title}</h1><p>הצעת מחיר: {report["spent_quoted_usd"]}$ (המחיר לא אומת מול גוגל)</p>{rows}'
            + (f'<h2>לא נוצר</h2><ul>{failed}</ul>' if failed else '') + '</html>')


def run(env, *, urlopen=None, sleep=None, out=print, github=request.urlopen, keyed=without_green, check=False) -> int:
    """`check`: every refusal, then stop before the first call (the workflow's step before the paid one)."""
    if env.get('GOOGLE_VIDEO_SAMPLE_CONFIRM') != CONFIRM:
        raise SystemExit(f'REFUSED: the confirmation text is {CONFIRM!r}; no call was made')
    look = env.get('GOOGLE_VIDEO_SAMPLE_LOOK')
    if look not in SAMPLES:
        raise SystemExit(f'REFUSED: the look must be one of {list(SAMPLES)}, not {look!r}; no call was made')
    pictures, clips = SAMPLES[look]
    if env.get('GITHUB_RUN_ATTEMPT', '1') != '1':
        raise SystemExit('REFUSED: a re-run would pay again; start a new run on purpose; no call was made')
    if not shutil.which('ffmpeg') and keyed is without_green:
        raise SystemExit('REFUSED: ffmpeg is not installed; no call was made')
    if env.get('GOOGLE_VIDEO_SAMPLE_ANOTHER_RUN') != ANOTHER and earlier_runs(env, github):
        raise SystemExit(f'REFUSED: the sample already ran once; another run needs the owner and the text {ANOTHER!r}; no call was made')
    if not str(env.get('GEMINI_API_KEY', '')).strip():
        raise SystemExit('REFUSED: GEMINI_API_KEY is not set; no call was made')
    # the explicit opt-in of this one process; the worker's own settings are not touched
    cfg = {k: v for k, v in env.items() if k == 'GEMINI_API_KEY' or k.startswith('OMNI_GOOGLE_IMAGE_')}
    cfg |= {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'}
    inner = MemorySubmissionJournal()
    inner.durable = True            # for this one process: nothing is resumed after it ends (see the module text)
    journal = GV.budget_journal(inner, build_id=BUILD, env=cfg, picture_cap=len(pictures), cap_usd=CAP_USD)
    store = MemoryArtifactStore()
    wait = {'sleep': sleep} if sleep else {}
    images = build_image_provider(cfg, journal=journal, artifact_store=store, urlopen=urlopen)
    if images is None:
        raise SystemExit('REFUSED: the Google picture provider is not configured; no call was made')
    studio = GV.open_studio(BUILD, env=cfg, journal=journal, artifact_store=store, urlopen=urlopen, **wait)
    planned = plan_usd(images, studio.resolution, pictures, clips)
    out(f'planned ({look}): {len(pictures)} pictures and {len(clips)} clips, {planned} USD quoted, cap {CAP_USD} USD')
    if planned > CAP_USD:
        raise SystemExit(f'REFUSED: {planned} USD is over the {CAP_USD} USD cap; no call was made')
    if check:
        return 0
    key, began = str(env['GEMINI_API_KEY']).strip(), time.monotonic()

    def clean(text):
        return redact(str(text).replace(key, '[KEY]'))
    folder = pathlib.Path(env.get('GOOGLE_VIDEO_SAMPLE_DIR') or 'google-video-sample')
    folder.mkdir(parents=True, exist_ok=True)
    report = {'look': look, 'planned_usd': str(planned), 'cap_usd': str(CAP_USD), 'resolution': studio.resolution, 'video_price_verified': PRICES[studio.resolution].verified,
              'video_price_source': PRICES[studio.resolution].source, 'spent_quoted_usd': '0', 'files': [], 'failed': []}

    def save():
        report['spent_quoted_usd'] = str(journal.spent_usd())
        # the repository is public, and the redaction layer does not know every shape of a key: the value itself is taken out
        (folder / 'sample.json').write_text(json.dumps(report, ensure_ascii=False, indent=1).replace(key, '[KEY]'), encoding='utf-8')
        (folder / 'index.html').write_text(page(report).replace(key, '[KEY]'), encoding='utf-8')

    def failed(name, reason):
        report['failed'].append({'name': name, 'reason': clean(reason)[:400]})
        out(f'::error title=google-video-sample {name}::{clean(reason)[:400]}')
        save()
    save()
    drawn = {}
    for name in pictures:
        try:
            payload = images.collect(images.submit(picture_requirement(name, pictures), idempotency_key=art_prefix(BUILD) + name)).payloads[0]
        except Exception as exc:        # noqa: BLE001 -- named in the report; the clips of this picture are not asked
            failed(name, f'{type(exc).__name__}: {exc}')
            continue
        drawn[name] = (payload.data, payload.mime_type)
        file = f'{name}.{payload.mime_type.rpartition("/")[2]}'
        (folder / file).write_bytes(payload.data)
        report['files'].append({'name': name, 'file': file, 'note': 'drawing'})
        save()
    for role, picture, seconds, ratio, description in clips:
        if picture not in drawn:
            failed(role, f'not asked: its picture {picture} was not made')
            continue
        started, tries, clip, came = time.monotonic(), 0, None, None
        while clip is None:
            tries += 1
            try:
                clip = GV.make_clip(studio, role=role, first_frame=drawn[picture], last_frame=None if role in ENDS_ELSEWHERE else drawn[picture], description=description,
                                    seconds=seconds, aspect_ratio=ratio, shows_person=False)
            except GV.VideoError as exc:
                row = journal.find(GV.video_prefix(BUILD) + role)
                request_id = row.provider_task_id if row else None
                came = exc.data or came         # a later try that brought nothing does not lose what an earlier one brought
                # with Google's id recorded the clip is paid for, and asking again only receives it
                if request_id and exc.code in ('unusable', 'timeout') and tries < FREE_TRIES and time.monotonic() - began < FREE_UNTIL_SECONDS:
                    out(f'{role}: {clean(exc)[:200]}; receiving it again, free (try {tries + 1} of {FREE_TRIES})')
                    (sleep or time.sleep)(FREE_PAUSE_SECONDS * tries)
                    continue
                if came:
                    video = came[4:8] == b'ftyp'
                    file = f'{role}-unchecked.{"mp4" if video else "bin"}'
                    (folder / file).write_bytes(came if video else came.replace(key.encode(), b'[KEY]'))
                    report['files'].append({'name': f'{role}-unchecked', 'file': file, 'note': 'DID NOT PASS THE CHECK: the bytes as they came',
                                            'request_id': request_id, 'checked': False})
                failed(role, f'{exc} (request id: {request_id or "none"}, tries: {tries})')
                break
        if clip is None:
            continue
        took = round(time.monotonic() - started, 1)
        (folder / f'{role}.mp4').write_bytes(clip.data)
        note = f'{clip.width}x{clip.height}, {clip.seconds} s, sound: {clip.audio}, quoted {clip.quoted_usd} USD, ready after {took} s'
        report['files'].append({'name': role, 'file': f'{role}.mp4', 'note': note + ''.join(f'; {p}' for p in clip.problems), 'request_id': clip.request_id,
                                'sha256': clip.sha256, 'quoted_usd': str(clip.quoted_usd), 'took_seconds': took, 'problems': list(clip.problems)})
        out(f'::notice title=google-video-sample {role}::{note}')
        save()
        if picture in ('fighter', 'hero', 'rival'):       # drawn on green
            file = f'{role}-no-green.mp4'
            try:
                keyed(folder / f'{role}.mp4', folder / file)
            except Exception as exc:        # noqa: BLE001 -- the paid clip is already saved; only this copy is missing, and it is said
                failed(f'{role}-no-green', f'{type(exc).__name__}: {getattr(exc, "stderr", b"") or exc}')
                continue
            report['files'].append({'name': f'{role}-no-green', 'file': file, 'note': 'the same clip without the green, no sound'})
            save()
    out(f'::notice title=google-video-sample::{len(report["files"])} files, {len(report["failed"])} failed, {report["spent_quoted_usd"]} USD quoted ({CAPABILITY})')
    return 1 if report['failed'] else 0


if __name__ == '__main__':
    ENV = dict(os.environ)
    if '--check' in sys.argv[1:]:       # this step gets only whether the key is there, never the key
        ENV['GEMINI_API_KEY'] = 'present' if ENV.get('GEMINI_API_KEY_IS_SET') == 'true' else ''
        sys.exit(run(ENV, check=True))
    sys.exit(run(ENV))
