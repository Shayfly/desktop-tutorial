"""Owner 2026-11-30: image generation moves to the professional tier, Replicate black-forest-labs/flux-1.1-pro
($0.04 per output image, outputs usable commercially). These tests pin the default, its price row, its licence basis and
its input shape. No paid call is made."""
import io
import json
from datetime import date
from decimal import Decimal

import pytest

from omni_prod.capabilities import CapabilityRequirement
from omni_prod.intelligence import prices, inventory
from omni_prod.providers.image_provider import ImageProviderConfig, MemorySubmissionJournal, build_image_provider
from omni_prod.providers import replicate_connection

MODEL = 'black-forest-labs/flux-1.1-pro'
SPEND_ON = {'OMNI_ZERO_COST_MODE': '0', 'OMNI_ALLOW_EXTERNAL_FALLBACK': '1'}


def test_default_model_is_flux_1_1_pro_and_not_schnell():
    assert replicate_connection.DEFAULT_MODEL == MODEL
    config = ImageProviderConfig.from_env({'REPLICATE_API_TOKEN': 'test-only-token'})
    assert config.model == MODEL
    assert 'schnell' not in config.model
    assert config.submit_path == '/models/' + MODEL + '/predictions'


def test_default_price_is_four_cents_with_a_source_and_commercial_use():
    config = ImageProviderConfig.from_env({'REPLICATE_API_TOKEN': 'test-only-token'})
    assert (config.estimated_usd_per_image, config.maximum_usd_per_image) == (Decimal('0.04'), Decimal('0.04'))
    assert config.billing_unit == 'output'
    assert config.price_source.startswith('https://replicate.com/pricing')
    assert config.commercial_use is True and 'commercial' in config.license.lower()


def test_the_model_has_a_source_backed_price_row():
    row = prices.price_at(MODEL, date(2026, 11, 30))
    assert row is not None, 'a connected image model needs a price row (paid execution refuses without one)'
    assert row.per_image == Decimal('0.04')
    assert row.source_url.startswith('https://replicate.com/')
    assert prices.validate() == []


def test_inventory_and_rights_name_the_same_model():
    assert MODEL in {e.provider_model_id for e in inventory.INVENTORY if e.provider_key == 'replicate'}
    rights = json.load(open('omni_prod/rights_sources.json', encoding='utf-8'))['sources']['platform_generated']
    assert MODEL in rights['right'] and 'commercial' in (rights['right'] + rights['basis']).lower()
    assert 'schnell' not in rights['right'] + rights['basis']


def _provider(transport):
    return build_image_provider({'REPLICATE_API_TOKEN': 'test-only-token', **SPEND_ON},
                                journal=MemorySubmissionJournal(), urlopen=transport)


def test_the_request_has_no_num_outputs_and_a_quantity_above_one_is_refused_before_any_call():
    seen = []

    def transport(req, timeout):
        seen.append(json.loads(req.data))
        return io.BytesIO(b'{"id":"p1","status":"starting"}')

    provider = _provider(transport)
    one = CapabilityRequirement(id='a', key='media.image.generate', purpose='hero', required=True, quantity=1,
                                constraints={'prompt': 'A bowl of ramen, photoreal', 'aspect_ratio': '16:9'})
    provider.submit(one, idempotency_key='k1')
    assert seen == [{'input': {'prompt': 'A bowl of ramen, photoreal', 'output_format': 'png', 'aspect_ratio': '16:9'}}]
    two = CapabilityRequirement(id='b', key='media.image.generate', purpose='hero', required=True, quantity=2,
                                constraints={'prompt': 'x'})
    with pytest.raises(ValueError):
        provider.submit(two, idempotency_key='k2')
    assert len(seen) == 1


# ---- review of d445ec50 (REQUEST_CHANGES): S1, S2, N1 ---------------------------------------------------------------
QUALIFIER = 'subject to any restrictions set forth'


def test_the_price_row_starts_on_the_day_the_price_was_read():
    # S1: with the schedule default (2026-10-01) the price answered for dates before it was read.
    assert prices.price_at(MODEL, date(2026, 11, 29)) is None
    assert prices.price_at(MODEL, date(2026, 11, 30)).effective_from == date(2026, 11, 30)


def _matrix_row(matrix):
    return next(m for m in matrix['models'] if m['provider_model_id'] == MODEL)


def test_the_licence_qualifier_is_kept_everywhere_the_terms_are_copied():
    # S2: "may use Outputs ... for personal or commercial purposes" is granted "subject to any restrictions ...".
    from omni_prod.intelligence import matrix
    config = ImageProviderConfig.from_env({'REPLICATE_API_TOKEN': 'test-only-token'})
    entry = next(e for e in inventory.INVENTORY if e.provider_model_id == MODEL)
    committed = json.load(open('PROVIDER_MATRIX.json', encoding='utf-8'))
    rights = json.load(open('omni_prod/rights_sources.json', encoding='utf-8'))['sources']['platform_generated']
    copies = {
        'OMNI_IMAGE_PROVIDER_LICENSE default': replicate_connection.DEFAULT_LICENSE,
        'config.license': config.license,
        'inventory.py': entry.commercial_usage_constraints,
        'PROVIDER_MATRIX.json': _matrix_row(committed)['commercial_usage_constraints'],
        'matrix.build()': _matrix_row(matrix.build())['commercial_usage_constraints'],
        'rights_sources.json right': rights['right'],
        'rights_sources.json basis': rights['basis'],
    }
    missing = [where for where, text in copies.items() if QUALIFIER not in text]
    assert missing == [], f'the qualifier is dropped in: {missing}'


def test_the_training_use_caveat_of_section_2b_is_recorded():
    from omni_prod.intelligence import matrix
    rights = json.load(open('omni_prod/rights_sources.json', encoding='utf-8'))['sources']['platform_generated']
    committed = json.load(open('PROVIDER_MATRIX.json', encoding='utf-8'))
    where = {'rights_sources.json': rights['right'],
             'PROVIDER_MATRIX.json known_limitations': _matrix_row(committed)['known_limitations'],
             'matrix.build() known_limitations': _matrix_row(matrix.build())['known_limitations']}
    assert [w for w, text in where.items() if '2(b)' not in text or 'training' not in text] == []


def test_only_the_exact_model_id_is_single_output():
    # N1: startswith() made flux-1.1-pro-ultra (a model nobody priced or approved here) inherit this rule.
    seen = []

    def transport(req, timeout):
        seen.append(json.loads(req.data))
        return io.BytesIO(b'{"id":"p1","status":"starting"}')

    env = replicate_connection.image_environment({'REPLICATE_API_TOKEN': 'test-only-token', **SPEND_ON})
    env['OMNI_IMAGE_PROVIDER_MODEL'] = MODEL + '-ultra'
    env['OMNI_IMAGE_PROVIDER_SUBMIT_PATH'] = '/models/' + MODEL + '-ultra/predictions'
    provider = build_image_provider(env, journal=MemorySubmissionJournal(), urlopen=transport)
    two = CapabilityRequirement(id='b', key='media.image.generate', purpose='hero', required=True, quantity=2,
                                constraints={'prompt': 'x'})
    provider.submit(two, idempotency_key='k3')
    assert seen[0]['input']['num_outputs'] == 2
