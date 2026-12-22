"""PR3b: the second pass of the owner's Google art (site_art.ItemArt), after the content document is written -- one picture per process step (3) and
per service card (4), from the item's real title -- and the price record that keeps the build cap a running total of what was really quoted.
No paid call and no network: the HTTP transport is the only fake; the Google provider, its journal, the idempotency keys, the caps, the page
fit, the section library, its site plan and the content generator are the real code."""
import json
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest import mock

import pytest

from omni_prod import site_art as SA
from omni_prod.generated_images import MARKER_PREFIX
from omni_prod.memory_adapters import MemoryArtifactStore
from tests.test_site_art import (ENV, NO_PLANNER, ON, OWNER, PROMPT, Durable, Transport, engine, install, install_strict, make_provider)


def sa_install(*args, **kw):
    kw.setdefault('planner_spend', NO_PLANNER)          # the planner spent nothing on these builds
    return SA.install(*args, **kw)

REAL = {**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.0336'}          # the price of one Google picture (write-env.sh)
DOC = {'sections': {'process': {'steps': [{'title': 'Choose the loaf'}, {'title': 'We bake it fresh'}, {'title': 'Pick it up warm'},
                                          {'title': 'A fourth step is not drawn'}]},
                    'services': {'items': [{'title': 'Sourdough bread'}, {'title': 'Birthday cakes'}, {'title': 'Pastries'}, {'title': 'Catering'},
                                           {'title': 'A fifth service is not drawn'}]}}}
SEVEN = ['step1', 'step2', 'step3', 'feature1', 'feature2', 'feature3', 'feature4']


def sheet():
    return SimpleNamespace(images={}, price=lambda ref: {'span': '50 NIS'} if ref == '@price:1' else None)


def run(*, t=None, store=None, journal=None, env=REAL, doc=DOC, eng=None, build='b1', story_open=True, prompt=PROMPT, translate=lambda s: s):
    """The first pass (install) and then the second (the document is written: the hook of the content engine)."""
    t = t or Transport()
    store = store or MemoryArtifactStore()
    journal = journal or Durable()
    eng = eng or engine(story_open=story_open)
    out = sa_install(eng, request={'user_id': OWNER, 'prompt': prompt}, prompt=prompt, build_id=build, translate=translate,
                     provider_factory=lambda: make_provider(t, env=env, store=store, journal=journal), env=ON, store=store)
    sh = sheet()
    hook = getattr(eng.core, 'site_item_art', None)
    if hook is not None:
        hook(doc, sh)
    return SimpleNamespace(t=t, store=store, journal=journal, eng=eng, sheet=sh, out=out, rep=eng.core.site_art, hook=hook)


# ---- the second pass --------------------------------------------------------------------------------------------------------------
def test_after_the_document_each_step_and_service_gets_its_own_picture_from_its_real_title():
    r = run()
    assert len(r.t.bodies) == 4 + 7                                       # hero, symbol, share, story, then the 3 steps and 4 services
    assert sorted(r.sheet.images) == ['service1', 'service2', 'service3', 'service4', 'step1', 'step2', 'step3']
    asked = json.dumps(r.t.bodies[4:])
    for title in ('Choose the loaf', 'We bake it fresh', 'Pick it up warm', 'Sourdough bread', 'Birthday cakes', 'Pastries', 'Catering'):
        assert title in asked
    assert 'A fourth step' not in asked and 'A fifth service' not in asked      # up to 3 steps and 4 services, as the owner said
    assert 'No text, no letters' in json.dumps(r.t.bodies[-1])
    assert [i['role'] for i in r.rep['images']][4:] == SEVEN
    assert r.sheet.images['step2']['src'].startswith(MARKER_PREFIX) and r.sheet.images['step2']['alt'] == 'We bake it fresh'


def test_the_pictures_are_bound_like_the_hero_and_the_keys_are_the_build_and_the_role():
    r = run()
    files = r.eng.core.repository_transform({'public/index.html': ''.join(f'<img src="{v["src"]}">' for v in r.sheet.images.values())})
    assert sum(1 for p in files if p.startswith('assets/148ai-image-')) >= 7
    for key in (f'b1:site-art:{role}' for role in SEVEN):
        assert r.journal.find(key + ':0') is not None
    assert all(v['src'] not in files['public/index.html'] for v in r.sheet.images.values())        # every marker became a file path


def test_the_second_pass_is_a_second_pass_the_four_first_roles_do_not_move():
    r = run()
    assert [i['role'] for i in r.rep['images']][:4] == ['hero', 'symbol', 'share', 'story']
    assert r.hook is not None and 'step1' not in SA.ROLES and 'feature1' not in SA.ROLES


def test_the_document_written_again_pays_nothing_again():
    r = run()
    before = len(r.t.bodies)
    r.hook(DOC, sheet())
    r.hook({'sections': {'process': {'steps': [{'title': 'A new title'}]}}}, sheet())     # a copy correction: the same key finds the paid picture
    assert len(r.t.bodies) == before


def test_a_repair_or_a_resumed_build_pays_nothing_for_the_items_either():
    first = run()
    n = len(first.t.bodies)
    again = run(t=first.t, store=first.store, journal=first.journal, eng=engine(story_open=True))
    assert len(again.t.bodies) == n and sorted(again.sheet.images) == sorted(first.sheet.images) and not again.rep['failed']


def test_an_item_the_provider_failed_stays_without_a_picture_the_build_goes_on_and_the_failure_is_in_the_evidence():
    from omni_prod.capability_executor import CapabilityProviderFailure
    t = Transport()
    p = make_provider(t, env=REAL)
    real, seen = p.submit, []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        if idempotency_key.endswith(':feature2'):
            raise CapabilityProviderFailure('HTTP 503')                   # before any payment, and it fails again on the retry
        return real(req, idempotency_key=idempotency_key)
    p.submit = submit
    eng = engine(story_open=True)
    sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s, provider_factory=lambda: p, env=ON)
    sh = sheet()
    eng.core.site_item_art(DOC, sh)                                       # does not raise
    assert 'service2' not in sh.images and len(sh.images) == 6
    assert seen.count('b1:site-art:feature2') == 2                        # one retry, no more
    rep = eng.core.site_art
    assert [f['role'] for f in rep['failed']] == ['feature2'] and rep['fallbacks'][-1]['role'] == 'feature2'
    assert 'nothing is drawn' in rep['fallbacks'][-1]['kept']
    assert rep['cost']['calls'] == 4 + 6                                  # the failed try was given back


def test_an_item_whose_outcome_is_unknown_is_not_asked_again_and_the_rest_are_not_asked_either():
    from omni_prod.capability_executor import CapabilityOutcomeUnknown
    t = Transport()
    p = make_provider(t, env=REAL)
    real, seen = p.submit, []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        if idempotency_key.endswith(':step2'):
            raise CapabilityOutcomeUnknown('lost response')
        return real(req, idempotency_key=idempotency_key)
    p.submit = submit
    eng = engine(story_open=True)
    sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s, provider_factory=lambda: p, env=ON)
    sh = sheet()
    eng.core.site_item_art(DOC, sh)
    assert seen.count('b1:site-art:step2') == 1 and 'b1:site-art:step3' not in seen and sorted(sh.images) == ['step1']
    assert [f['role'] for f in eng.core.site_art['failed']][0] == 'step2'
    assert all('unknown outcome' in f['reason'] or f['role'] == 'step2' for f in eng.core.site_art['failed'])


def test_the_hero_still_fails_the_build_loudly_and_an_item_never_does():
    t = Transport(fail_on={1, 2})                                         # the hero's request and its retry both fail
    eng = engine(story_open=True)
    with pytest.raises(SA.SiteArtHeroFailed):
        sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s,
                   provider_factory=lambda: make_provider(t, env=REAL), env=ON)
    t2, eng2 = Transport(), engine(story_open=True)
    sa_install(eng2, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b2', translate=lambda s: s,
               provider_factory=lambda: make_provider(t2, env=REAL), env=ON)
    t2.fail_on = {len(t2.bodies) + n for n in range(1, 30)}              # every item request now fails
    with mock.patch.object(SA.ItemArt, '_run', side_effect=RuntimeError('the pass broke')):
        eng2.core.site_item_art(DOC, sheet())                              # never raises
    assert eng2.core.site_art['failed'][-1]['role'] == 'items'


def test_no_item_pictures_when_the_flag_is_off_or_the_account_is_not_the_owners_or_the_customer_wants_none():
    for user, env, prompt in ((OWNER, {}, PROMPT), ('usr_someone_else', ON, PROMPT), (OWNER, ON, PROMPT.replace('Phone', 'No images please. Phone'))):
        eng = engine(story_open=True)
        sa_install(eng, request={'user_id': user, 'prompt': prompt}, prompt=prompt, build_id='b1', translate=lambda s: s,
                   provider_factory=lambda: make_provider(Transport(), env=REAL), env=env)
        assert getattr(eng.core, 'site_item_art', None) is None
    assert {'role': 'items', 'reason': 'the customer asked for no pictures'} in eng.core.site_art['skipped']


def test_a_business_no_type_could_name_gets_no_item_pictures_and_says_why():
    eng = engine(story_open=True)
    from tests.test_site_art import BRIEFS
    sa_install(eng, request={'user_id': OWNER, 'prompt': BRIEFS['flower shop']}, prompt=BRIEFS['flower shop'], build_id='b1', translate=lambda s: s,
               provider_factory=lambda: make_provider(Transport(), env=REAL), env=ON, classify=lambda text: '')
    assert getattr(eng.core, 'site_item_art', None) is None
    assert {'role': 'items', 'reason': SA.NO_TYPE} in eng.core.site_art['skipped']


def test_item_list_takes_the_first_three_steps_and_four_services_and_skips_an_item_with_no_title():
    doc = {'sections': {'process': {'steps': [{'title': 'a'}, {'title': ' '}, {'desc': 'x'}, {'title': 'd'}]}, 'services': {'items': []}}}
    assert SA.item_list(doc) == [('step1', 'step1', 'a')]
    assert SA.item_list({}) == [] and len(SA.item_list(DOC)) == 7


# ---- the price record and the running total ---------------------------------------------------------------------------------------
def test_the_price_of_each_request_is_kept_before_it_is_sent():
    r = run()
    for role in SA.ALL_ROLES[:4] + tuple(SEVEN):
        assert SA.recorded_price(r.store, None, 'b1', role) == Decimal('0.0336')
    assert SA.recorded_price(r.store, None, 'b1', 'hero') == Decimal('0.0336')


def test_a_price_that_cannot_be_kept_sends_nothing():
    class Full(MemoryArtifactStore):
        def put_bytes(self, key, data):
            if key.endswith('price.txt'):
                raise OSError('disk full')
            return super().put_bytes(key, data)
    t = Transport()
    store = Full()
    eng = engine(story_open=True)
    with pytest.raises(SA.SiteArtHeroFailed):                             # the hero is the one picture that stops a build
        sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s,
                   provider_factory=lambda: make_provider(t, env=REAL, store=store), env=ON, store=store)
    assert not t.bodies and 'disk full' in eng.core.site_art['failed'][0]['reason']      # no price record, no request


def test_a_different_price_for_a_key_already_kept_is_refused():
    store = MemoryArtifactStore()
    rec = SA.price_recorder(store, None, 'b1')
    rec('hero', Decimal('0.0336'))
    rec('hero', Decimal('0.0336'))                                         # the same price again: the same record
    with pytest.raises(SA.SiteArtError):
        rec('hero', Decimal('0.30'))


def test_a_full_repeat_build_of_eleven_pictures_is_not_blocked_and_a_new_item_is_asked():
    """The old bound counted every paid role at the picture cap (0.35): ten paid pictures were 3.50 USD, over the 3.00 cap, so an eleventh
    picture was refused when the whole build had really cost 0.34 USD. The kept prices sum to what was quoted."""
    first = run(doc={'sections': {'process': DOC['sections']['process'], 'services': {'items': DOC['sections']['services']['items'][:3]}}})
    assert len(first.t.bodies) == 10 and first.rep['cost']['build_upper_bound_usd'] == '0.3360'
    again = run(t=first.t, store=first.store, journal=first.journal, eng=engine(story_open=True))
    assert len(again.t.bodies) == 11 and not again.rep['failed']          # the repeat asks only the one item the first run did not have
    assert again.rep['cost']['build_upper_bound_usd'] == '0.3696' and sorted(again.sheet.images) == sorted(
        ['step1', 'step2', 'step3', 'service1', 'service2', 'service3', 'service4'])


def test_the_sum_of_earlier_spend_uses_the_kept_prices_and_the_picture_cap_for_a_role_with_no_record():
    r = run()
    paid, total = SA.earlier_spend(make_provider(r.t, env=REAL, store=r.store, journal=r.journal), r.store, None, 'b1', SA.ALL_ROLES)
    assert paid == set(SA.ALL_ROLES[:4]) | set(SEVEN) and total == Decimal('0.0336') * 11
    paid, total = SA.earlier_spend(make_provider(r.t, env=REAL, store=r.store, journal=r.journal), MemoryArtifactStore(), None, 'b1', SA.ALL_ROLES)
    assert total == SA.MAX_IMAGE_USD * 11                                  # no record anywhere: the safe upper bound, as in PR3a


def test_the_build_cap_still_stops_a_request_that_would_cross_it_with_the_kept_prices():
    env = {**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.30'}                # 11 x 0.30 = 3.30 > 3.00: the tenth picture would cross it
    r = run(env=env)
    assert len(r.t.bodies) <= 10 and r.rep['failed']
    assert Decimal(r.rep['cost']['build_upper_bound_usd']) <= SA.MAX_BUILD_USD


# ---- the section library, the site plan and the page check -------------------------------------------------------------------------
def _content(images=True):
    from omni_prod import section_library as L
    pics = [{'src': f'148ai-image-{n}', 'alt': f'alt {n}', 'width': 320, 'height': 240} for n in range(1, 5)]
    return {'name': 'n', 'phone': '050-1234567', 'hero': {'title': 't', 'lead': 'l', 'cta': 'c'},
            'services': {'title': 's', 'nav': 'sv', 'items': [('a', 'x'), ('b', 'y'), ('c', 'z'), ('d', 'w')], **({'item_images': pics} if images else {})},
            'process': {'title': 'p', 'nav': 'pr', 'steps': [('one', 'x'), ('two', 'y'), ('three', 'z')],
                        **({'item_images': [None, pics[0], pics[1]]} if images else {})}}


def test_the_library_draws_an_item_picture_where_one_exists_and_nothing_where_none_does():
    from omni_prod import section_library as L
    html = L.services(_content(), 'plain') + L.process(_content(), 'plain')
    assert html.count('<figure class="item-img">') == 4 + 2 and 'src="148ai-image-3"' in html
    steps = L.process(_content(), 'plain')
    assert steps.index('<li><h3>one</h3>') >= 0 and '<li><figure class="item-img"><img src="148ai-image-1"' in steps    # step two holds the first picture
    plain = L.services(_content(False), 'plain') + L.process(_content(False), 'plain')
    assert 'item-img' not in plain


def test_the_library_draws_the_item_picture_in_the_list_layout_too():
    from omni_prod import section_library as L
    c = {**_content(), '_layout': {**{k: v[0] for k, v in L.LAYOUTS.items()}, 'services': 'list'}}
    assert L.services(c, 'plain').count('item-img') >= 4


def test_the_teaser_cuts_the_pictures_with_the_items_and_the_plan_counts_them_on_the_page_that_shows_them():
    from omni_prod.section_library import site_plan as SP
    cut = SP.teaser('services', _content()['services'], 2)
    assert len(cut['items']) == 2 and len(cut['item_images']) == 2
    plan = {'pages': [{'file': 'index.html', 'sections': ['hero', 'services', 'process'], 'teasers': {'services': 2}}]}
    planned = SP.planned_images(_content(), plan)
    assert [(i['place'], i['src']) for i in planned if i['place'] in ('service', 'step')] == [
        ('service', '148ai-image-1'), ('service', '148ai-image-2'), ('step', '148ai-image-1'), ('step', '148ai-image-2')]


def test_the_page_check_names_a_planned_item_picture_that_is_not_on_the_page():
    from omni_prod.section_library import site_plan as SP
    page = {'file': 'index.html', 'sections': ['services'], 'teasers': {}}
    planned = SP.planned_images(_content(), {'pages': [page]})
    html = '<!doctype html><html><head><title>t</title></head><body><header></header><main><section id="services"></section></main></body></html>'
    assert planned and all(i['file'] == 'index.html' for i in planned)
    findings = SP.check_site({'public/index.html': html}, {'kind': 'k', 'pages': [{'file': 'index.html', 'sections': [], 'teasers': {}, 'head': 'x'}]},
                             images=planned)['findings']
    assert any('the planned service picture is not on the page' in f for f in findings)


# ---- the content generator calls the hook, once the copy stands ---------------------------------------------------------------------
class TheGenerator(unittest.TestCase):
    def test_the_generator_gives_the_item_art_the_document_and_renders_its_pictures(self):
        from tests.test_site_content_agents import routed
        from tests.test_site_content_engine import PROMPT as SITE_PROMPT, ScriptedGateway
        from omni_prod import generated_images as GI
        gw = ScriptedGateway()
        engine = routed(gw)
        seen = {}
        t = Transport()
        store = MemoryArtifactStore()
        provider = make_provider(t, env=REAL, store=store)
        state = {'english': 'a law firm', 'kind': 'category', 'unavailable': None, 'stop': None,
                 'spend': {'quoted': Decimal('0'), 'calls': 0, 'earlier': Decimal('0')}}
        engine.site_item_art = SA.ItemArt(engine, provider, build_id='b1', translate=lambda s: 'a labour law consultation for an employee',
                                          store=store, project_id=None, state=state, report={}, prompt=SITE_PROMPT)
        patches = engine.generator.generate(engine.architect.create_spec(SITE_PROMPT))
        html = dict((p.path, p.content) for p in patches)
        page = next(v for k, v in html.items() if k.endswith('index.html'))
        self.assertEqual(len(t.bodies), 7)                                 # the fixture holds 4 services and 3 steps
        self.assertEqual(page.count('class="item-img"'), 7)
        self.assertTrue(all(img.marker in page or img.uri for img in engine.generated_images))
        served = engine.repository_transform({k: v for k, v in html.items()})
        self.assertNotIn(MARKER_PREFIX, next(v for k, v in served.items() if k.endswith('index.html')))
        self.assertEqual(sum(1 for k in served if '148ai-image-' in k), 7)

    def test_without_the_hook_the_page_has_no_item_picture(self):
        from tests.test_site_content_agents import routed
        from tests.test_site_content_engine import PROMPT as SITE_PROMPT, ScriptedGateway
        engine = routed(ScriptedGateway())
        patches = engine.generator.generate(engine.architect.create_spec(SITE_PROMPT))
        self.assertNotIn('item-img', ''.join(p.content for p in patches if p.path.endswith('.html')))


# ---- more of the running total -----------------------------------------------------------------------------------------------------
def test_a_kept_price_over_the_picture_cap_or_unreadable_counts_at_the_cap():
    store = MemoryArtifactStore()
    store.put_bytes(SA.price_key(None, 'b1', 'hero'), b'9')
    store.put_bytes(SA.price_key(None, 'b1', 'symbol'), b'not a number')
    t = Transport()
    p = make_provider(t, env=REAL, store=store)
    for role in ('hero', 'symbol'):
        p.journal.begin(SA.idempotency_key('b1', role) + ':0', provider=p.name)          # an earlier attempt may have paid for both
    paid, total = SA.earlier_spend(p, store, None, 'b1', SA.ALL_ROLES)
    assert paid == {'hero', 'symbol'} and total == SA.MAX_IMAGE_USD * 2


def test_a_role_the_first_attempt_never_asked_is_not_blocked_by_the_roles_it_did_ask_that_are_stored():
    """Eight pictures at 0.30 are 2.40 of the 3.00; the new story picture makes 2.70. It is the ONE new picture that counts against the cap,
    not every role the attempt wants (the four first-pass roles, of which three are paid already)."""
    env = {**ENV, 'OMNI_GOOGLE_IMAGE_MAXIMUM_USD': '0.30'}
    small = {'sections': {'process': DOC['sections']['process'], 'services': {'items': DOC['sections']['services']['items'][:2]}}}
    first = run(env=env, doc=small, story_open=False)
    assert len(first.t.bodies) == 8 and not first.rep['failed']
    again = run(env=env, doc=small, t=first.t, store=first.store, journal=first.journal, eng=engine(story_open=True))
    assert len(again.t.bodies) == 9 and not again.rep['failed'] and again.rep['cost']['build_upper_bound_usd'] == '2.70'


# ---- PR5: the item pictures under the one build cap of the planner and this module (the coordinator, 2026-12-22) -----------------------------------
def planner_of(usd):
    return lambda build: (0, Decimal(str(usd)))


def total_paid(rep):
    return Decimal(rep['cost']['build_upper_bound_usd'])


def test_the_items_share_the_build_cap_with_the_planner_the_hero_first_and_the_total_never_passes_three_usd():
    t = Transport()
    store, journal, eng = MemoryArtifactStore(), Durable(), engine(story_open=True)
    sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s, planner_spend=planner_of('2.60'),
               provider_factory=lambda: make_provider(t, env=ENV, store=store, journal=journal), env=ON, store=store)     # ENV prices a picture at 0.12
    sh = sheet()
    eng.core.site_item_art(DOC, sh)
    rep = eng.core.site_art
    assert rep['images'][0]['role'] == 'hero'                                     # the hero was asked first and alone fits
    assert total_paid(rep) <= Decimal('3.00') and rep['planner']['usd'] == '2.60'
    refused = [f for f in rep['fallbacks'] if 'planner pictures' in f['reason']]
    assert refused and all(f['role'] in SEVEN + ['symbol', 'share', 'story'] for f in refused)
    assert len(sh.images) == len([i for i in rep['images'] if i['role'] in SEVEN]) and len(sh.images) < 7       # some items stay without a picture, the build goes on


def test_a_spent_build_cap_stops_the_hero_and_no_item_is_asked():
    t = Transport()
    with pytest.raises(SA.SiteArtHeroFailed):                                    # 2.95 + 0.12 > 3.00: the hero is refused, the build stops, no item is asked
        sa_install(engine(story_open=True), request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s,
                   planner_spend=planner_of('2.95'), provider_factory=lambda: make_provider(t, env=ENV), env=ON)
    assert t.bodies == []


def test_the_bound_of_the_second_pass_is_unknown_when_the_planner_spend_was_never_read():
    eng, rep = engine(story_open=True), {}
    state = {'spend': {'earlier': Decimal('0'), 'quoted': Decimal('0'), 'calls': 0, 'earlier_roles': set()}, 'unavailable': None,
             'stop': 'the planner spend could not be read', 'kind': 'bakery', 'english': 'a bakery'}
    SA.ItemArt(eng, None, build_id='b1', translate=lambda s: s, store=None, project_id=None, state=state, report=rep, prompt=PROMPT)(DOC, sheet())
    assert rep['cost']['build_upper_bound_usd'] == 'unknown' and [f['role'] for f in rep['fallbacks']] == SEVEN
    rep['planner'] = {'images': 0, 'usd': '0', 'source': SA.PLANNER_SOURCE}                  # read: the bound is a number again
    SA.ItemArt(eng, None, build_id='b1', translate=lambda s: s, store=None, project_id=None, state=state, report=rep, prompt=PROMPT)(DOC, sheet())
    assert rep['cost']['build_upper_bound_usd'] == '0'


def test_eleven_pictures_in_a_row_add_a_measured_time_and_the_second_pass_is_bounded_by_its_budget():
    from tests.test_site_art import Clock
    for seconds, retried in ((15, False), (15, True)):
        clock = Clock()
        t = Transport(clock=clock, seconds=seconds)
        store, journal, eng = MemoryArtifactStore(), Durable(), engine(story_open=True)
        p = make_provider(t, env=REAL, store=store, journal=journal)
        if retried:                                              # every item fails once before payment and is retried: 14 calls, not 7
            real, seen = p.submit, {}

            def submit(req, idempotency_key, real=real, seen=seen):
                seen[idempotency_key] = seen.get(idempotency_key, 0) + 1
                if ':feature' in idempotency_key or ':step' in idempotency_key:
                    if seen[idempotency_key] == 1:
                        clock.now += seconds
                        from omni_prod.capability_executor import CapabilityProviderFailure
                        raise CapabilityProviderFailure('HTTP 503')
                return real(req, idempotency_key=idempotency_key)
            p.submit = submit
        sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s, provider_factory=lambda: p,
                   env=ON, store=store, clock=clock)
        first = clock.now - 1000.0
        sh = sheet()
        eng.core.site_item_art(DOC, sh)
        second = clock.now - 1000.0 - first
        assert first <= 4 * seconds + 1                                                     # the first pass: four pictures
        if not retried:
            assert second == 7 * seconds and len(sh.images) == 7                             # 105 s: the items add less than two minutes
        else:
            assert second <= SA.STEP_BUDGET_SECONDS + seconds                               # never past the step budget plus the call under way
            assert len(sh.images) < 7 and eng.core.site_art['fallbacks']                    # the items the budget cut stay without a picture, said so
            assert any('budget' in f['reason'] for f in eng.core.site_art['fallbacks'])


# ---- the picture belongs to its title, not to its place (the money reviewer of 6a42e511, B1 / S1 / S2 / N3 / N4) ----------------------------------
SERVICES = [{'title': t} for t in ('Sourdough bread', 'Birthday cakes', 'Pastries', 'Catering')]


def with_services(titles, steps=None):
    return {'sections': {'process': DOC['sections']['process'], 'services': {'items': [{'title': t} for t in titles]}}}


def role_of(rep, place):
    return next(i['role'] for i in rep['items'] if i['place'] == place)


def test_a_resumed_build_whose_model_wrote_the_services_in_another_order_puts_each_picture_next_to_its_own_title():
    first = run()
    roles = {t['title']: role_of(first.rep, f'service{n + 1}') for n, t in enumerate(SERVICES)}
    titles = ['Catering', 'Pastries', 'Birthday cakes', 'Sourdough bread']                    # the same four, in the reverse order
    again = run(t=first.t, store=first.store, journal=first.journal, eng=engine(story_open=True), doc=with_services(titles))
    assert len(again.t.bodies) == len(first.t.bodies)                                         # nothing new was asked
    for n, title in enumerate(titles):
        assert role_of(again.rep, f'service{n + 1}') == roles[title]                          # the picture made for this title
        assert again.sheet.images[f'service{n + 1}']['alt'] == title


def test_a_title_the_model_rewrote_gets_no_picture_that_belongs_to_another_title_and_the_others_keep_theirs():
    r = run()
    old_asked = len(r.t.bodies)
    sh = sheet()
    r.eng.core.site_item_art(DOC, sh)                                                          # the same sheet the engine keeps between its rounds
    assert 'service1' in sh.images
    r.eng.core.site_item_art(with_services(['Wedding cakes', 'Birthday cakes', 'Pastries', 'Catering']), sh)      # the first service was rewritten
    assert 'service1' not in sh.images                                                         # not the picture of 'Sourdough bread'
    assert sorted(sh.images) == ['service2', 'service3', 'service4', 'step1', 'step2', 'step3']
    assert [sh.images[f'service{n}']['alt'] for n in (2, 3, 4)] == ['Birthday cakes', 'Pastries', 'Catering']
    assert len(r.t.bodies) == old_asked                                                        # and nothing more was paid: at most seven item pictures a build


def test_a_service_that_was_refused_and_then_rewritten_never_asks_the_old_title_under_the_new_one():
    from omni_prod.capability_executor import CapabilityProviderFailure
    t = Transport()
    p = make_provider(t, env=REAL)
    real, seen = p.submit, []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        if idempotency_key.endswith(':feature1'):
            raise CapabilityProviderFailure('HTTP 503')
        return real(req, idempotency_key=idempotency_key)
    p.submit = submit
    eng = engine(story_open=True)
    sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s, provider_factory=lambda: p, env=ON)
    first = sheet()
    eng.core.site_item_art(DOC, first)
    assert 'service1' not in first.images
    sh = sheet()
    eng.core.site_item_art(with_services(['Wedding cakes', 'Birthday cakes', 'Pastries', 'Catering']), sh)
    assert 'service1' not in sh.images                                                         # the role stays bound to the first title: no picture, no request
    assert seen.count('b1:site-art:feature1') == 2
    assert 'Wedding cakes' not in json.dumps(t.bodies)


def test_a_price_reference_in_a_title_is_the_span_in_the_alt_and_never_reaches_the_prompt_or_the_translator():
    asked = []
    doc = with_services(['Birthday cake @price:1', 'Pastries'])
    r = run(doc=doc, translate=lambda s: asked.append(s) or s)
    assert r.sheet.images['service1']['alt'] == 'Birthday cake 50 NIS'
    assert '@price' not in json.dumps(r.t.bodies) and all('@price' not in a for a in asked)


def test_a_title_with_control_characters_or_too_long_reaches_the_prompt_clean_and_short():
    doc = with_services(['Cake\x07\x00 with\n  candles ' + 'x' * 400])
    r = run(doc=doc)
    sent = json.dumps(r.t.bodies[-1])
    assert '\\u0007' not in sent and '\\u0000' not in sent and 'x' * (SA.MAX_ITEM_TITLE + 1) not in sent
    assert SA.item_titles('A\x07  B', sheet())[1] == 'A B' and len(SA.item_titles('y' * 400, sheet())[1]) == SA.MAX_ITEM_TITLE


def test_an_item_the_build_cap_refuses_is_not_translated_first():
    sources = []
    hebrew = ['לחם מחמצת', 'עוגות יום הולדת', 'מאפים', 'קייטרינג']
    t = Transport()
    eng, store, journal = engine(story_open=True), MemoryArtifactStore(), Durable()
    sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: sources.append(s) or 'a plain English line',
               planner_spend=planner_of('2.30'), provider_factory=lambda: make_provider(t, env=ENV, store=store, journal=journal), env=ON, store=store)
    before = len(sources)
    sh = sheet()
    eng.core.site_item_art({'sections': {'process': {'steps': [{'title': 'שלב ראשון'}]}, 'services': {'items': [{'title': h} for h in hebrew]}}}, sh)
    refused = [f for f in eng.core.site_art['fallbacks'] if 'a cap of the build' in f['reason']]
    asked = eng.core.site_art.get('items', [])
    assert refused and asked and len(sources) - before == len(asked)   # a title is translated only for a picture that is asked


def test_the_item_pictures_sit_next_to_their_own_title_on_the_page_with_a_hole_in_the_middle_and_the_render_keeps_the_order():
    from omni_prod import section_library as L
    from omni_prod.site_content.render import _item_images
    pics = {f'service{n}': {'src': f'148ai-image-{n}', 'alt': f'alt {n}'} for n in (1, 3)}
    sh = SimpleNamespace(images=pics)
    assert _item_images(sh, 'service', 4) == {'item_images': [pics['service1'], None, pics['service3'], None]}
    content = {'name': 'n', 'phone': '050-1234567', 'hero': {'title': 't', 'lead': 'l', 'cta': 'c'},
               'services': {'title': 's', 'nav': 'sv', 'items': [('a', 'x'), ('b', 'y'), ('c', 'z'), ('d', 'w')], **_item_images(sh, 'service', 4)},
               'process': {'title': 'p', 'nav': 'pr', 'steps': [('one', 'x')]}}
    html = L.services(content, 'plain')
    import re
    cards = re.findall(r'<article class="card">(.*?)</article>', html, re.S)
    assert len(cards) == 4
    assert 'src="148ai-image-1"' in cards[0] and '<h3>a</h3>' in cards[0]
    assert 'item-img' not in cards[1] and 'src="148ai-image-3"' in cards[2] and '<h3>c</h3>' in cards[2] and 'item-img' not in cards[3]


def test_an_unknown_outcome_in_the_first_pass_stops_the_second_pass_too():
    from omni_prod.capability_executor import CapabilityOutcomeUnknown
    t = Transport()
    p = make_provider(t, env=REAL)
    real, seen = p.submit, []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        if idempotency_key.endswith(':symbol'):
            raise CapabilityOutcomeUnknown('the answer was lost')
        return real(req, idempotency_key=idempotency_key)
    p.submit = submit
    eng = engine(story_open=True)
    sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s, provider_factory=lambda: p, env=ON)
    sh = sheet()
    eng.core.site_item_art(DOC, sh)
    assert sh.images == {} and not [k for k in seen if ':step' in k or ':feature' in k]


def test_a_paid_picture_whose_title_record_is_lost_is_never_placed_even_when_the_order_changed():
    first = run()
    for key in [k for k in first.store.objects if k.endswith('price.txt') and 'site-art-title' in k]:
        del first.store.objects[key]                                                          # the records of the titles are lost; the pictures are stored and paid
    titles = ['Catering', 'Pastries', 'Birthday cakes', 'Sourdough bread']
    again = run(t=first.t, store=first.store, journal=first.journal, eng=engine(story_open=True), doc=with_services(titles))
    assert len(again.t.bodies) == len(first.t.bodies)                                         # nothing new was asked
    assert [p for p in again.sheet.images if p.startswith('service')] == []                   # a paid role without its title is not free, so it is placed nowhere


def test_replace_places_again_by_title_and_asks_for_nothing():
    r = run()
    asked = len(r.t.bodies)
    sh = sheet()
    r.eng.core.site_item_art.replace(with_services(['Catering', 'Wedding cakes', 'Birthday cakes', 'Sourdough bread']), sh)
    assert len(r.t.bodies) == asked
    assert sorted(p for p in sh.images if p.startswith('service')) == ['service1', 'service3', 'service4']      # 'Wedding cakes' has no picture
    assert [sh.images[f'service{n}']['alt'] for n in (1, 3, 4)] == ['Catering', 'Birthday cakes', 'Sourdough bread']
    fresh = run(t=r.t, store=r.store, journal=r.journal, eng=engine(story_open=True))
    other = sheet()
    fresh.eng.core.site_item_art.replace(with_services(['Catering', 'Pastries']), other)       # a new process: the pictures are read back by their titles
    assert len(r.t.bodies) == asked and sorted(p for p in other.images if p.startswith('service')) == ['service1', 'service2']


def test_replace_buys_nothing_even_when_a_role_is_free_for_a_new_title():
    r = run(doc=with_services(['Sourdough bread', 'Pastries']))                              # two of the four service roles are paid; two are free
    asked = len(r.t.bodies)
    sh = sheet()
    r.eng.core.site_item_art.replace(with_services(['Sourdough bread', 'Pastries', 'Wedding cakes']), sh)
    assert len(r.t.bodies) == asked and sorted(p for p in sh.images if p.startswith('service')) == ['service1', 'service2']


def test_replace_does_not_ask_again_for_a_title_whose_request_was_refused_before():
    from omni_prod.capability_executor import CapabilityProviderFailure
    t = Transport()
    p = make_provider(t, env=REAL)
    real, seen = p.submit, []

    def submit(req, idempotency_key):
        seen.append(idempotency_key)
        if idempotency_key.endswith(':feature1'):
            raise CapabilityProviderFailure('HTTP 503')
        return real(req, idempotency_key=idempotency_key)
    p.submit = submit
    eng = engine(story_open=True)
    sa_install(eng, request={'user_id': OWNER, 'prompt': PROMPT}, prompt=PROMPT, build_id='b1', translate=lambda s: s, provider_factory=lambda: p, env=ON)
    eng.core.site_item_art(DOC, sheet())
    before = list(seen)
    sh = sheet()
    eng.core.site_item_art.replace(DOC, sh)
    assert seen == before and 'service1' not in sh.images and 'service2' in sh.images
