"""Warehouse 153 (extends 137): the provider-independent song/video layer. No network, no spend (the one real provider: tests/test_google_video.py)."""
from __future__ import annotations

import ast
import threading
from decimal import Decimal
from pathlib import Path

import pytest

from omni_prod.capabilities import CapabilityRequirement
from omni_prod.intelligence import media_providers as M
from omni_prod.provider_contracts import (CapabilityArtifact, CapabilityProvider, ProviderArtifactPayload,
                                          ProviderCapability, ProviderExecutionResult, ProviderQuote,
                                          ProviderTaskHandle, ProviderTaskState)

ROOT = Path(__file__).resolve().parents[1]


class FakeMediaProvider:
    """A test double. Lives only here; omni_prod must never name it (test_no_production_path_reaches_the_fake)."""
    test_double = True
    paid_external = False
    durable_idempotency = True
    durable_result_retrieval = True

    def __init__(self, name='fake-media', kinds=('song', 'video')):
        self.name = name
        self.kinds = kinds
        self.submits = {}
        self.network_calls = 0

    def capabilities(self):
        return tuple(ProviderCapability(M.MEDIA_CAPABILITY[k], ('audio/mpeg' if k == 'song' else 'video/mp4',), True)
                     for k in self.kinds)

    def health(self):
        return 'HEALTHY'

    def quote(self, requirement):
        return ProviderQuote(self.name, requirement.key, Decimal('0'), Decimal('0'), 'test-double', 'item', Decimal(1))

    def submit(self, requirement, *, idempotency_key):
        if not idempotency_key.strip():
            raise ValueError('idempotency_key must not be empty')
        tid = self.submits.setdefault(idempotency_key, f'task-{len(self.submits) + 1}')
        return ProviderTaskHandle(self.name, tid, requirement.id, idempotency_key)

    def poll(self, handle):
        return ProviderTaskState('SUCCEEDED', 1.0)

    def collect(self, handle):
        data = b'fake-bytes'
        art = CapabilityArtifact('a1', 'audio/mpeg', '0' * 64, len(data), self.name, 'media.music.generate')
        return ProviderExecutionResult((art,), Decimal('0'), {}, {'test_double': True},
                                       (ProviderArtifactPayload('audio/mpeg', data, 'a.mp3'),))

    def cancel(self, handle):
        return None


def assert_media_contract(provider, kind, *, key='k1', constraints=None):
    """The contract every media provider must meet, run on the fake here and on the real one in tests/test_google_video.py."""
    assert isinstance(provider, CapabilityProvider)
    cap = M.MEDIA_CAPABILITY[kind]
    assert cap in {c.capability_key for c in provider.capabilities()}
    req = CapabilityRequirement(id='r1', key=cap, purpose='test', required=True, constraints=constraints or {})
    q = provider.quote(req)
    assert q.capability_key == cap and q.provider == provider.name
    h1 = provider.submit(req, idempotency_key=key)
    h2 = provider.submit(req, idempotency_key=key)
    assert h1.provider_task_id == h2.provider_task_id, 'same idempotency key must not start a second paid task'
    assert provider.poll(h1).terminal
    assert provider.collect(h1).artifacts


def test_the_contract_holds_for_the_fake_for_both_kinds():
    for kind in ('song', 'video'):
        assert_media_contract(FakeMediaProvider(), kind)


def test_the_contract_catches_a_provider_that_double_submits():
    class Bad(FakeMediaProvider):
        def submit(self, requirement, *, idempotency_key):
            self.submits[object()] = 1
            return ProviderTaskHandle(self.name, f't{len(self.submits)}', requirement.id, idempotency_key)
    with pytest.raises(AssertionError, match='second paid task'):
        assert_media_contract(Bad(), 'song')


def test_no_provider_configured_is_a_loud_error_for_each_kind():
    reg = M.media_registry()
    for kind in ('song', 'video'):
        with pytest.raises(M.MediaProviderNotConfigured, match=M.ENV_FLAG[kind] + ' is not set'):
            M.resolve(kind, reg, {})
        with pytest.raises(M.MediaProviderNotConfigured):
            M.resolve(kind, reg, {M.ENV_FLAG[kind]: '   '})


def test_the_production_list_holds_only_what_the_owner_chose_and_an_empty_environment_resolves_nothing():
    assert M.PRODUCTION_PROVIDERS == ('google_video', 'google_music', 'venice_video')          # the owner 2026-12-22, video and music of games in his account; 2026-12-27, the Venice trial
    for kind in M.MEDIA_CAPABILITY:
        with pytest.raises(M.MediaProviderNotConfigured):
            M.resolve(kind, M.media_registry(), {})


def test_unknown_kind_and_unregistered_name_raise():
    reg = M.media_registry([FakeMediaProvider()], allow_test_doubles=True)
    with pytest.raises(ValueError, match='unknown media kind'):
        M.resolve('podcast', reg, {})
    with pytest.raises(M.MediaProviderNotConfigured, match='not a registered'):
        M.resolve('song', reg, {'OMNI_MEDIA_PROVIDER_SONG': 'nope'}, allow_test_doubles=True)


def test_a_provider_without_the_capability_is_not_chosen():
    reg = M.media_registry([FakeMediaProvider(kinds=('song',))], allow_test_doubles=True)
    with pytest.raises(M.MediaProviderNotConfigured, match='not a registered media.video.generate'):
        M.resolve('video', reg, {'OMNI_MEDIA_PROVIDER_VIDEO': 'fake-media'}, allow_test_doubles=True)


def test_swapping_the_provider_is_one_flag_and_no_caller_change():
    a, b = FakeMediaProvider('fake-a'), FakeMediaProvider('fake-b')
    reg = M.media_registry([a, b], allow_test_doubles=True)
    assert M.resolve('song', reg, {'OMNI_MEDIA_PROVIDER_SONG': 'fake-a'}, allow_test_doubles=True) is a
    assert M.resolve('song', reg, {'OMNI_MEDIA_PROVIDER_SONG': 'fake-b'}, allow_test_doubles=True) is b


def test_a_test_double_is_refused_unless_tests_allow_it():
    with pytest.raises(M.MediaProviderNotConfigured, match='test double'):
        M.media_registry([FakeMediaProvider()])
    reg = M.media_registry([FakeMediaProvider()], allow_test_doubles=True)
    with pytest.raises(M.MediaProviderNotConfigured, match='test double'):
        M.resolve('song', reg, {'OMNI_MEDIA_PROVIDER_SONG': 'fake-media'})


def test_a_real_looking_provider_not_in_the_production_list_is_refused():
    class Real(FakeMediaProvider):
        test_double = False
    with pytest.raises(M.MediaProviderNotConfigured, match='PRODUCTION_PROVIDERS'):
        M.media_registry([Real('some-vendor')])


def _production_sources():
    for p in sorted((ROOT / 'omni_prod').rglob('*.py')):
        yield p, ast.parse(p.read_text(encoding='utf-8'))


def reaches_the_fake(tree) -> list[str]:
    found = []
    for n in ast.walk(tree):
        if isinstance(n, ast.keyword) and n.arg == 'allow_test_doubles' and isinstance(n.value, ast.Constant) and n.value.value:
            found.append('allow_test_doubles=True')
        if isinstance(n, (ast.Name, ast.Attribute, ast.ClassDef)):
            nm = getattr(n, 'id', None) or getattr(n, 'attr', None) or getattr(n, 'name', None)
            if nm and 'FakeMedia' in nm:
                found.append(nm)
        if isinstance(n, ast.Assign) and any(getattr(t, 'id', getattr(t, 'attr', '')) == 'test_double' for t in n.targets) \
                and isinstance(n.value, ast.Constant) and n.value.value is True:
            found.append('test_double = True')
        if isinstance(n, ast.ImportFrom) and (n.module or '').split('.')[0] == 'tests' and n.level == 0:
            found.append('import tests')
        if isinstance(n, ast.Import) and any(a.name.split('.')[0] == 'tests' for a in n.names):
            found.append('import tests')
    return found


def test_no_production_path_reaches_the_fake():
    bad = {str(p.relative_to(ROOT)): hits for p, t in _production_sources() if (hits := reaches_the_fake(t))}
    assert not bad, f'a test double or its switch is reachable from omni_prod: {bad}'


def test_the_reachability_check_sees_each_spelling():
    for src, want in (('resolve(k, r, allow_test_doubles=True)', 'allow_test_doubles=True'),
                      ('x = FakeMediaProvider()', 'FakeMediaProvider'),
                      ('class P:\n    test_double = True', 'test_double = True'),
                      ('from tests.x import y', 'import tests'), ('import tests.x', 'import tests')):
        assert want in reaches_the_fake(ast.parse(src)), src
    assert reaches_the_fake(ast.parse('resolve(k, r, allow_test_doubles=False)')) == []


def test_the_fake_makes_no_network_call():
    import socket
    real = socket.socket.connect
    def boom(*a, **k):
        raise AssertionError('network call')
    socket.socket.connect = boom
    try:
        assert_media_contract(FakeMediaProvider(), 'song')
    finally:
        socket.socket.connect = real


def test_the_matrix_names_both_gaps_and_stays_current():
    from omni_prod.intelligence import matrix
    m = matrix.build()
    gaps = {g['capability']: g for g in m['capability_gaps']}
    for cap in M.MEDIA_CAPABILITY.values():
        assert gaps[cap]['state'] == 'NOT_CONNECTED'
    assert matrix.validate(m) == []


def test_the_matrix_refuses_a_production_media_provider_without_an_inventory_entry(monkeypatch):
    from omni_prod.intelligence import matrix
    monkeypatch.setattr(M, 'PRODUCTION_PROVIDERS', ('some-vendor',))
    assert any('some-vendor' in p for p in matrix.validate())
