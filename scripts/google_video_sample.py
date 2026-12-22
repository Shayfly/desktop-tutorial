#!/usr/bin/env python3
"""The first sample of Google's video for games (the owner 2026-12-22: a first sample at about 3 USD): one fighter (stand, walk, punch,
hit) and one looping live background. Run by hand only, by .github/workflows/google-video-sample.yml.

It runs the REAL code of a game build: the Google picture provider, omni_prod/game_video.make_clip, the video provider and the one-cap
journal, here with a hard cap of 3 USD. Everything is quoted before the first call; over the cap means no call at all. A clip that
failed is reported and never asked again. The files, sample.json and index.html (a page that plays them) go to
GOOGLE_VIDEO_SAMPLE_DIR as soon as each exists. Exit 0 only when all were made.

The journal lives in this process, so ONE start = at most 3 USD, and a second start is a new spend: a re-run of the same workflow run
is refused. The video prices are not verified against Google (providers/google_video.PRICES): the cap is of quotes, not of the bill.
"""
from __future__ import annotations

import html
import json
import os
import pathlib
import sys
from decimal import Decimal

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
LOOK = 'Polished hand-painted cartoon game art, clean shapes, warm light, an original design that copies no existing character or game.'
PICTURES = {      # name: (ratio, prompt)
    'fighter': ('9:16', f'{LOOK} One full-body martial arts fighter in a red training uniform with a black belt, seen from the side facing right, in a relaxed '
                        'fighting stance, feet on one ground line, the whole body inside the picture with room around it. Plain flat pure green (#00FF00) '
                        'background, no shadow, no text.'),
    'background': ('16:9', f'{LOOK} A side-view fighting stage: a stone courtyard at sunset with paper lanterns, cloth banners, distant hills and drifting '
                           'clouds. A clear flat floor along the bottom third, no people, no text.'),
}
KEEP = ('The camera is locked and does not move. The character stays in the same place, at the same size, facing right, whole body visible. The background stays '
        'plain flat pure green (#00FF00) with no shadow.')
CLIPS = (         # role, picture (first and last frame), seconds, ratio, description
    ('fighter-stand', 'fighter', 4, '9:16', f'The fighter breathes and sways lightly in the stance, the belt ends moving. {KEEP}'),
    ('fighter-walk', 'fighter', 4, '9:16', f'The fighter walks forward on the spot with full natural steps, as on a treadmill. {KEEP}'),
    ('fighter-punch', 'fighter', 3, '9:16', f'The fighter throws one fast, powerful straight punch and returns to the stance. {KEEP}'),
    ('fighter-hit', 'fighter', 3, '9:16', f'The fighter is struck by an unseen blow, recoils with the head and chest, then recovers to the stance. {KEEP}'),
    ('background-loop', 'background', 10, '16:9', 'The place is alive: clouds drift, lanterns sway, banners move in the wind, the light flickers softly. The camera '
                                                  'is locked and does not move.'),
)


def picture_requirement(name):
    ratio, prompt = PICTURES[name]
    return CapabilityRequirement(f'sample-{name}', 'media.image.generate', 'the first video sample', True,
                                 constraints={'prompt': prompt, 'aspect_ratio': ratio})


def plan_usd(images) -> Decimal:
    """The quotes of everything this run may ask, before any call. An unknown price stops the run here."""
    total = Decimal('0')
    for name in PICTURES:
        quote = images.quote(picture_requirement(name))
        if unpriced(quote.pricing_version):
            raise SystemExit('REFUSED: the picture price is not configured; no call was made')
        total += quote.maximum_cost_usd
    return total + sum((PRICES['1080p'].usd_per_second * seconds + OVERHEAD_USD for _r, _p, seconds, _a, _d in CLIPS), Decimal('0'))


def page(report) -> str:
    rows = ''.join(
        f'<figure><figcaption>{html.escape(r["name"])}: {html.escape(r.get("note", ""))}</figcaption>'
        + (f'<video src="{r["file"]}" autoplay loop muted controls playsinline></video>' if r['file'].endswith('.mp4') else f'<img src="{r["file"]}" alt="">')
        + '</figure>' for r in report['files'])
    failed = ''.join(f'<li>{html.escape(f["name"])}: {html.escape(f["reason"])}</li>' for f in report['failed'])
    return ('<!doctype html><html lang="he" dir="rtl"><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>דוגמת וידאו ראשונה</title>'
            '<style>body{font-family:sans-serif;margin:16px;background:#fff;color:#111}figure{margin:0 0 24px}video,img{max-width:100%;max-height:70vh}</style>'
            f'<h1>דוגמת וידאו ראשונה</h1><p>הצעת מחיר: {report["spent_quoted_usd"]}$ (המחיר לא אומת מול גוגל)</p>{rows}'
            + (f'<h2>לא נוצר</h2><ul>{failed}</ul>' if failed else '') + '</html>')


def run(env, *, urlopen=None, sleep=None, out=print) -> int:
    if env.get('GOOGLE_VIDEO_SAMPLE_CONFIRM') != CONFIRM:
        raise SystemExit(f'REFUSED: the confirmation text is {CONFIRM!r}; no call was made')
    if env.get('GITHUB_RUN_ATTEMPT', '1') != '1':
        raise SystemExit('REFUSED: a re-run would pay again; start a new run on purpose; no call was made')
    if not str(env.get('GEMINI_API_KEY', '')).strip():
        raise SystemExit('REFUSED: GEMINI_API_KEY is not set; no call was made')
    # the explicit opt-in of this one process; the worker's own settings are not touched
    cfg = {k: v for k, v in env.items() if k == 'GEMINI_API_KEY' or k.startswith('OMNI_GOOGLE_IMAGE_')}
    cfg |= {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1', 'OMNI_MEDIA_PROVIDER_VIDEO': 'google_video'}
    inner = MemorySubmissionJournal()
    inner.durable = True            # for this one process: nothing is resumed after it ends (see the module text)
    journal = GV.budget_journal(inner, build_id=BUILD, env=cfg, picture_cap=len(PICTURES), cap_usd=CAP_USD)
    store = MemoryArtifactStore()
    wait = {'sleep': sleep} if sleep else {}
    images = build_image_provider(cfg, journal=journal, artifact_store=store, urlopen=urlopen)
    if images is None:
        raise SystemExit('REFUSED: the Google picture provider is not configured; no call was made')
    studio = GV.open_studio(BUILD, env=cfg, journal=journal, artifact_store=store, urlopen=urlopen, **wait)
    planned = plan_usd(images)
    out(f'planned: {len(PICTURES)} pictures and {len(CLIPS)} clips, {planned} USD quoted, cap {CAP_USD} USD')
    if planned > CAP_USD:
        raise SystemExit(f'REFUSED: {planned} USD is over the {CAP_USD} USD cap; no call was made')
    folder = pathlib.Path(env.get('GOOGLE_VIDEO_SAMPLE_DIR') or 'google-video-sample')
    folder.mkdir(parents=True, exist_ok=True)
    report = {'planned_usd': str(planned), 'cap_usd': str(CAP_USD), 'video_price_verified': PRICES['1080p'].verified,
              'video_price_source': PRICES['1080p'].source, 'spent_quoted_usd': '0', 'files': [], 'failed': []}

    def save():
        report['spent_quoted_usd'] = str(journal.spent_usd())
        (folder / 'sample.json').write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding='utf-8')
        (folder / 'index.html').write_text(page(report), encoding='utf-8')

    def failed(name, reason):
        report['failed'].append({'name': name, 'reason': redact(reason)[:400]})
        out(f'::error title=google-video-sample {name}::{redact(reason)[:400]}')
        save()
    save()
    drawn = {}
    for name in PICTURES:
        try:
            payload = images.collect(images.submit(picture_requirement(name), idempotency_key=art_prefix(BUILD) + name)).payloads[0]
        except Exception as exc:        # noqa: BLE001 -- named in the report; the clips of this picture are not asked
            failed(name, f'{type(exc).__name__}: {exc}')
            continue
        drawn[name] = (payload.data, payload.mime_type)
        file = f'{name}.{payload.mime_type.rpartition("/")[2]}'
        (folder / file).write_bytes(payload.data)
        report['files'].append({'name': name, 'file': file, 'note': 'drawing'})
        save()
    for role, picture, seconds, ratio, description in CLIPS:
        if picture not in drawn:
            failed(role, f'not asked: its picture {picture} was not made')
            continue
        try:
            clip = GV.make_clip(studio, role=role, first_frame=drawn[picture], last_frame=drawn[picture], description=description,
                                seconds=seconds, aspect_ratio=ratio)
        except GV.VideoError as exc:
            row = journal.find(GV.video_prefix(BUILD) + role)
            failed(role, f'{exc} (request id: {(row and row.provider_task_id) or "none"})')
            continue
        (folder / f'{role}.mp4').write_bytes(clip.data)
        note = f'{clip.width}x{clip.height}, {clip.seconds} s, sound: {clip.audio}, quoted {clip.quoted_usd} USD'
        report['files'].append({'name': role, 'file': f'{role}.mp4', 'note': note + ''.join(f'; {p}' for p in clip.problems), 'request_id': clip.request_id,
                                'sha256': clip.sha256, 'quoted_usd': str(clip.quoted_usd), 'problems': list(clip.problems)})
        out(f'::notice title=google-video-sample {role}::{note}')
        save()
    out(f'::notice title=google-video-sample::{len(report["files"])} files, {len(report["failed"])} failed, {report["spent_quoted_usd"]} USD quoted ({CAPABILITY})')
    return 1 if report['failed'] else 0


if __name__ == '__main__':
    sys.exit(run(dict(os.environ)))
