"""The image model never sees Hebrew (owner 2026-11-30: "never let the image model draw Hebrew text").

An image model asked for a Hebrew name draws wrong letters. The business name is set later, from a real font, by
compose.py. So everything that reaches the image provider -- prompt, constraints, and the final HTTP body -- must be
plain ASCII. This is checked at the LAST boundary (the urlopen the provider uses), not only where the prompt is built.
"""
from __future__ import annotations

import json
from typing import Any


class ScriptToImageModel(ValueError):
    """A non-ASCII character (Hebrew, Arabic, ...) was about to be sent to the image model."""


def first_non_ascii(value: Any) -> str | None:
    if isinstance(value, str):
        return next((c for c in value if ord(c) > 127), None)
    if isinstance(value, dict):
        return next((c for v in list(value.keys()) + list(value.values()) if (c := first_non_ascii(v))), None)
    if isinstance(value, (list, tuple)):
        return next((c for v in value if (c := first_non_ascii(v))), None)
    return None


def assert_ascii(value: Any, where: str) -> None:
    bad = first_non_ascii(value)
    if bad is not None:
        raise ScriptToImageModel(f'{where} carries U+{ord(bad):04X}: only English (ASCII) text goes to the image model; '
                                 'translate the request first and set the business name from a font, never from the model')


def guarded_urlopen(inner):
    """The provider's urlopen with a check on every request body before it leaves."""
    def opener(req, *args, **kwargs):
        body = getattr(req, 'data', None)
        if body:
            assert_ascii(json.loads(body.decode('utf-8')), 'the request to the image provider')
        assert_ascii(req.full_url, 'the image provider URL')
        return inner(req, *args, **kwargs)
    return opener
