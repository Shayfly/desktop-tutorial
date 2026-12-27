"""Provider-independent media layer (warehouse 153, extends 137): song and video.

The contract is the one that already exists (`provider_contracts.CapabilityProvider`) and the registry is the one that
already exists (`provider_registry.ProviderRegistry`); this module adds only what they lack for media: which capability
a media kind means, which provider the deployment chose, and the loud refusal when none was chosen.

Video has one real provider, `google_video` (the owner 2026-12-22: "מאשר לך תחבר את הוידאו של הגוגל"; games of his account only,
omni_prod/game_video.py). Song has one, `google_music` (the owner 2026-12-22: music for games of his account only, omni_prod/game_music.py;
a song for a website or as a product stays in the warehouse, 137/153). Nothing is chosen by default: an unset flag raises for both. A test double (`test_double =
True`) is refused by every registry built here unless the caller says `allow_test_doubles=True`, and a CI test walks
`omni_prod/` for that spelling, so the fake in the tests cannot be reached from a production path (law 1).

    OMNI_MEDIA_PROVIDER_SONG=<provider name>    OMNI_MEDIA_PROVIDER_VIDEO=<provider name>
"""
from __future__ import annotations

import os
from typing import Mapping

from ..provider_contracts import CapabilityProvider
from ..provider_registry import ProviderRegistry

MEDIA_CAPABILITY = {'song': 'media.music.generate', 'video': 'media.video.generate'}
ENV_FLAG = {'song': 'OMNI_MEDIA_PROVIDER_SONG', 'video': 'OMNI_MEDIA_PROVIDER_VIDEO'}

# The providers the production code may register. Adding a name here is the owner's decision (google_video, google_music: 2026-12-22), and the
# provider matrix validator then requires an inventory entry for it (matrix.validate).
PRODUCTION_PROVIDERS: tuple[str, ...] = ('google_video', 'google_music')
PRODUCTION_PROVIDERS += ('venice_video',)          # the owner 2026-12-27: MiniMax through Venice, a trial on the characters of a game


class MediaProviderNotConfigured(RuntimeError):
    """No provider is configured for this media kind. Never answered with a substitute, a stub or a silent skip."""


def media_registry(providers=(), *, allow_test_doubles: bool = False) -> ProviderRegistry:
    """A ProviderRegistry that refuses a test double unless the caller allows it (only tests do)."""
    for p in providers:
        _check_registrable(p, allow_test_doubles)
    return ProviderRegistry(providers)


def _check_registrable(provider, allow_test_doubles: bool) -> None:
    if getattr(provider, 'test_double', False) and not allow_test_doubles:
        raise MediaProviderNotConfigured(f'{provider.name}: a test double is not registrable outside tests')
    if not allow_test_doubles and provider.name not in PRODUCTION_PROVIDERS:
        raise MediaProviderNotConfigured(
            f'{provider.name}: not in PRODUCTION_PROVIDERS (a provider is added by an owner decision, with an inventory entry)')


def resolve(kind: str, registry: ProviderRegistry, env: Mapping[str, str] | None = None, *,
            allow_test_doubles: bool = False) -> CapabilityProvider:
    """The provider the deployment chose for `kind`, or a loud error. Unknown kind, unset flag, a name that is not
    registered for the capability, or a provider that does not expose it, all raise."""
    if kind not in MEDIA_CAPABILITY:
        raise ValueError(f'unknown media kind {kind!r}; known: {sorted(MEDIA_CAPABILITY)}')
    env = os.environ if env is None else env
    flag = ENV_FLAG[kind]
    name = str(env.get(flag, '')).strip()
    if not name:
        raise MediaProviderNotConfigured(f'no {kind} provider configured: {flag} is not set')
    capability = MEDIA_CAPABILITY[kind]
    chosen = [p for p in registry.providers_for(capability) if p.name == name]
    if not chosen:
        registered = sorted(p.name for p in registry.providers_for(capability))
        raise MediaProviderNotConfigured(f'{flag}={name!r} is not a registered {capability} provider (registered: {registered})')
    provider = chosen[0]
    _check_registrable(provider, allow_test_doubles)
    return provider
