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
