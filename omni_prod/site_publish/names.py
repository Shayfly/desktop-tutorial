"""The address rules (spec section 3.3). The reserved names are global data: they are read from the database
(site_reserved_names, migration 051), never from a constant of the branch (CLAUDE.md section 4), and compared after the
name is normalized (lower case, one trailing dot removed), so 'Admin' and 'admin.' are the same name."""
from __future__ import annotations

import re
from typing import Iterable

NAME = re.compile(r'^[a-z][a-z0-9-]*[a-z0-9]$')
MIN_LEN, MAX_LEN = 3, 40


class NameRefused(ValueError):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code            # 'not_allowed' | 'reserved'


def normalize(raw) -> str:
    name = str(raw or '').strip().lower()
    return name[:-1] if name.endswith('.') else name


def allowed(name: str) -> bool:
    return bool(MIN_LEN <= len(name) <= MAX_LEN and NAME.match(name) and '--' not in name)


def is_reserved(name: str, rows: Iterable[tuple[str, str]]) -> bool:
    """rows are (name, kind) from site_reserved_names; an unknown kind raises (it is never read as 'free')."""
    for entry, kind in rows:
        if kind == 'exact':
            hit = name == entry
        elif kind == 'prefix':
            hit = name.startswith(entry)
        elif kind == 'contains':
            hit = entry in name
        else:
            raise ValueError(f'unknown reserved-name kind {kind!r}')
        if hit:
            return True
    return False


def check(raw, reserved_rows: Iterable[tuple[str, str]]) -> str:
    """The normalized name, or NameRefused."""
    name = normalize(raw)
    if not allowed(name):
        raise NameRefused('not_allowed')
    if is_reserved(name, reserved_rows):
        raise NameRefused('reserved')
    return name
