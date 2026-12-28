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
    core.repository_transform = _Replacing(getattr(core, 'repository_transform', None), items)
    core.executor = PG.PicturesExecutor(core.executor, items)
    core.own_picture_places = tuple(dict.fromkeys(i['place'] for i in items))     # site_art buys no picture for these
    _LOG.info('OWN_PICTURES project=%s pictures=%d places=%d', project_id, len(items), len(core.own_picture_places))
    return items


class _Replacing(PG.Transform):
    """In a build, a part that shows several pictures keeps them and gets the customer's beside them."""

    def __call__(self, repo):
        try:
            return super().__call__(repo)
        except PG.PlaceError:
            for it in self.items:
                it['op'] = 'add'
            return super().__call__(repo)
