"""Shared by tests/test_site_publish.py and tests/test_site_publish_pg.py (warehouse 131).

`content_repository()` is a REAL content-route repository: the owner's law-firm production row (build bld_b0eb47a5, the
fixture tests/test_site_content_render.py asserts by its prompt hash) run through the platform's own fact sheet and render.
`Bucket` stands in for the object store (S3 / R2): the one external boundary. It differs from the real store in one way
that matters here and is on purpose: a put over an existing key overwrites (S3 does), and it can be told to refuse puts or
to hand back altered bytes."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import test_site_content_render as T          # noqa: E402  (the production-row fixture of the content route)
from omni_prod.site_content import facts as Fx   # noqa: E402
from omni_prod.site_content import render as R   # noqa: E402

_CACHE: dict = {}


def content_repository(*, title_suffix: str = '') -> dict:
    """The content route's repository for the production row; `title_suffix` makes a different page (another version)."""
    if 'base' not in _CACHE:
        contract = T.contract()
        html, _ = T.render(c=contract)
        spec = SimpleNamespace(acceptance=[SimpleNamespace(id='accept-site-content'), SimpleNamespace(id='CUSTOMER-FACTS')])
        sheet = Fx.fact_sheet(T.PROMPT)
        bound = R.binds(sheet, contract, '2026')
        _CACHE['base'] = R.repository(T.FIXTURE['scripted_content'], sheet, html, spec=spec, contract=contract, bound=bound,
                                      order_names=[T.TITLES[k] for k in T.ORDER[1:]])
    repo = dict(_CACHE['base'])
    if title_suffix:
        assert '</title>' in repo['public/index.html']
        repo['public/index.html'] = repo['public/index.html'].replace('</title>', f'{title_suffix}</title>', 1)
    return repo


class Bucket:
    def __init__(self):
        self.objects: dict[str, bytes] = {}
        self.refuse_puts = False
        self.puts = 0

    def put_bytes(self, key, data):
        if self.refuse_puts:
            raise ConnectionError('the object store refused the write')
        self.puts += 1
        self.objects[key] = bytes(data)

    def get_bytes(self, key, **_):
        return self.objects[key]


class Outside:
    """A visitor on another network: it asks the public address and gets what the public code answers. It reaches the REAL
    serve() (the sites app's own function) and nothing else; there is no network in the test. `wrong` maps a path to bytes
    the 'internet' returns instead (a stale edge, a broken route)."""

    def __init__(self, store, bucket, domain, wrong=None, down=False):
        self.store, self.bucket, self.domain, self.wrong, self.down = store, bucket, domain, wrong or {}, down
        self.asked: list[str] = []

    def __call__(self, url: str):
        from omni_prod.site_publish import serve
        self.asked.append(url)
        if self.down:
            raise ConnectionError('no route to host')
        parts = urlsplit(url)
        assert parts.scheme == 'https', url
        status, _headers, body = serve.serve(self.store, self.bucket, parts.netloc, parts.path or '/', self.domain)
        path = parts.path or '/'
        if status == 200 and path in self.wrong:
            body = self.wrong[path]
        return status, body
