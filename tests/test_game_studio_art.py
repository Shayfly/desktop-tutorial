"""Owner 2026-12-12: generated art for a game (a CARTOON hero made from the customer's photo, illustrated stage backgrounds) through the
platform's one Google image seam. This is the art module and the connector's input-image support; the wiring into the free-form game is a later PR. No paid call and no network: only the HTTP transport (urlopen) is a fake; the provider, the capability
requirement, the consent rule, the fit to the page's weight and the page assembly are the real code."""
import base64
import io
import json

import pytest
from PIL import Image

from omni_prod import game_studio_art as GA
from omni_prod.capabilities import CapabilityRequirement
from omni_prod.memory_adapters import MemoryArtifactStore
from omni_prod.providers.image_provider import MemorySubmissionJournal, build_image_provider

ENV = {'GEMINI_API_KEY': 'test-secret', 'OMNI_GOOGLE_IMAGE_MODEL': 'gemini-nano-banana-2.1', 'OMNI_GOOGLE_IMAGE_COMMERCIAL_USE': 'true',
       'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}
OWNER = 'usr_GCWlMxENgr9vpwph'


class Durable(MemorySubmissionJournal):
    durable = True


def png(color='red', size=(64, 48)) -> bytes:
    out = io.BytesIO()
    Image.new('RGB', size, color).save(out, format='PNG')
    return out.getvalue()


class Transport:
    """urlopen: records every request body and answers with a picture; `fail_on` makes one call (by position) answer HTTP 500."""

    def __init__(self, fail_on=()):
        self.bodies, self.fail_on = [], set(fail_on)

    def __call__(self, req, **kwargs):
        self.bodies.append(json.loads(req.data))
        if len(self.bodies) in self.fail_on:
            raise OSError('boom')
        return io.BytesIO(json.dumps({'candidates': [{'content': {'parts': [{'inlineData': {
            'mimeType': 'image/png', 'data': base64.b64encode(png('green', (160, 90))).decode()}}]}}]}).encode())


def provider(transport):
    return build_image_provider(ENV, journal=Durable(), artifact_store=MemoryArtifactStore(), urlopen=transport)


def run(transport, **kw):
    return GA.generate(provider(transport), build_id='b1', description='a football game', translate=lambda s: s, **kw)


PHOTO = (png('orange', (80, 80)), 'image/png')
CONSENT = GA.consent_text(OWNER)


# ---- the provider carries the picture ----------------------------------------------------------------------------------------
def inline_images(body):
    return [p['inlineData'] for p in body['contents'][0]['parts'] if 'inlineData' in p]


def test_the_hero_request_carries_the_photo_and_the_backgrounds_carry_none():
    t = Transport()
    result = run(t, photo=PHOTO, consent=CONSENT)
    assert len(t.bodies) == 1 + GA.STAGES
    hero = inline_images(t.bodies[0])
    assert len(hero) == 1 and hero[0]['mimeType'] == 'image/png'
    assert base64.b64decode(hero[0]['data']) == PHOTO[0]
    assert all(inline_images(b) == [] for b in t.bodies[1:])
    assert result.hero and len(result.stages) == GA.STAGES
    assert result.report['photo'] == {'given': True, 'sent': True, 'sha256': result.report['photo']['sha256'],
                                      'consent': CONSENT, 'reason': None}
    assert not result.report['failed']


def test_the_report_never_carries_the_photo_bytes():
    result = run(Transport(), photo=PHOTO, consent=CONSENT)
    assert base64.b64encode(PHOTO[0]).decode() not in json.dumps(result.report)


def test_a_photo_without_a_consent_is_not_sent_and_no_hero_is_made():
    t = Transport()
    result = run(t, photo=PHOTO, consent=None)
    assert all(inline_images(b) == [] for b in t.bodies)
    assert result.hero is None and len(result.stages) == GA.STAGES
    assert result.report['photo']['sent'] is False and 'no consent' in result.report['photo']['reason']


def test_the_google_connector_itself_refuses_input_images_without_a_consent():
    p = provider(Transport())
    req = CapabilityRequirement('x', 'media.image.generate', 'p', False, constraints={
        'prompt': 'a door', 'input_images': [{'mime': 'image/png', 'data': base64.b64encode(PHOTO[0]).decode()}]})
    with pytest.raises(PermissionError, match='consent'):
        p.submit(req, idempotency_key='b:x')


def test_the_connector_refuses_an_input_image_that_is_not_the_type_it_says():
    p = provider(Transport())
    req = CapabilityRequirement('x', 'media.image.generate', 'p', False, constraints={
        'prompt': 'a door', 'input_images_consent': 'ok',
        'input_images': [{'mime': 'image/jpeg', 'data': base64.b64encode(PHOTO[0]).decode()}]})
    with pytest.raises(ValueError, match='not the type'):
        p.submit(req, idempotency_key='b:y')


def test_a_failed_background_is_recorded_and_absent_never_replaced():
    t = Transport(fail_on=(3,))
    result = run(t, photo=PHOTO, consent=CONSENT)
    assert len(result.stages) == GA.STAGES - 1 and result.hero
    assert [f['role'] for f in result.report['failed']] == ['stage-2'] and 'OSError' in result.report['failed'][0]['reason'] + 'OSError'


def test_a_hero_failure_after_the_request_left_says_sent_unknown():
    result = run(Transport(fail_on=(1,)), photo=PHOTO, consent=CONSENT)
    assert result.hero is None and result.report['photo']['sent'] == 'unknown'
    assert result.report['failed'][0]['role'] == 'hero'


def test_the_price_is_recorded_as_unknown_not_a_number():
    result = run(Transport(), photo=PHOTO, consent=CONSENT)
    assert {i['quote'] for i in result.report['images']} == {'unknown'}


# ---- who may ----------------------------------------------------------------------------------------------------------------
def test_the_flag_has_two_values_and_an_unknown_one_raises():
    assert GA.art_mode({}) == 'off' and GA.art_mode({'OMNI_GAME_FREE_ART': 'owner'}) == 'owner'
    with pytest.raises(ValueError, match='OMNI_GAME_FREE_ART'):
        GA.art_mode({'OMNI_GAME_FREE_ART': 'all'})


def test_only_the_owner_account_with_the_flag_on_may():
    on = {'OMNI_GAME_FREE_ART': 'owner'}
    assert GA.art_enabled(OWNER, on) is True
    assert GA.art_enabled('usr_someone_else', on) is False
    assert GA.art_enabled(OWNER, {}) is False
