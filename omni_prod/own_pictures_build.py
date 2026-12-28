"""The build side of the customer's own pictures at named places (own_pictures.py): the approved request's lines are read
here, each picture is loaded owner-checked with the digest the request bound, and the platform puts it at its place after
generation and after every repair. The build is not accepted until each one is shown there."""
from __future__ import annotations

import logging

from . import own_pictures as OP
from . import own_pictures_page as PG
from .attachments import AttachmentRepository

_LOG = logging.getLogger(__name__)


def install(engine, *, prompt: str, pool, store, project_id, account_id: str) -> list[dict]:
    """Nothing for a request with no such line, and nothing with the flag off for this account: main's behaviour."""
    found = OP.bindings(prompt)
    if not found or not OP.enabled(account_id):
        return []
    if pool is None or store is None:
        raise ValueError('the customer\'s pictures require durable attachment storage')
    repo = AttachmentRepository(pool, store)
    items = []
    for b in found:
        row = repo.get(project_id=project_id, account_id=account_id, attachment_id=b['id'])
        if row['sha256'] != b['sha256']:
            raise ValueError(f'own picture {b["n"]}: digest changed')
        items.append(PG.item(repo.read(row), row['mime'], attachment=b['id'], place=b['place'], mode=b['mode'],
                             new=b['new'], op='replace' if b['mode'] == 'picture' and sum(
                                 OP.key(x['place']) == OP.key(b['place']) for x in found) == 1 else 'add', index=b['n']))
    core = getattr(engine, 'core', engine)
    transform = core.repository_transform = _Replacing(getattr(core, 'repository_transform', None), items)
    core.executor = PG.PicturesExecutor(core.executor, items, transform)
    core.own_picture_items = items
    core.own_picture_places = tuple(dict.fromkeys(i['place'] for i in items))     # site_art buys no picture for these
    _LOG.info('OWN_PICTURES project=%s pictures=%d places=%d', project_id, len(items), len(core.own_picture_places))
    return items


def evidence(engine, repository) -> dict:
    """What the delivered pages hold of the customer's pictures: nothing for a build without any. `not_placed` is said to
    the customer by name; `own_sections` are the places that got a section of their own."""
    items = getattr(getattr(engine, 'core', engine), 'own_picture_items', None)
    if not items:
        return {}
    pages = [(repository or {})[p] for p in PG.pages(repository or {})]
    shown = [i for i in items if any(f'data-148-own="{i["mark"]}"' in page for page in pages)]
    own = [i['place'] for i in shown if any(f'data-148-part="{PG._part_id(i["place"])}"' in page for page in pages)]
    lost = [i['place'] for i in items if i not in shown]
    if lost:
        _LOG.error('OWN_PICTURE_NOT_PLACED places=%d', len(set(lost)))
    return {'own_pictures': {'placed': len(shown), 'own_sections': list(dict.fromkeys(own)),
                             'not_placed': list(dict.fromkeys(lost))}}


class _Replacing(PG.Transform):
    """In a build, a part that shows several pictures keeps them and gets the customer's beside them, and a place the
    pages do not have gets a section of its own."""
    own_section = True

    def __call__(self, repo):
        try:
            return super().__call__(repo)
        except PG.PlaceError:
            for it in self.items:
                it['op'] = 'add'
            return super().__call__(repo)
