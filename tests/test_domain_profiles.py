"""Site profiles (the site-level plan, section 7 layer A, 2026-12-04): every domain file ends with `## 12. Site profile`
and the sectors without a domain file have a profile-only file. The generator turns them into `typical_sections`,
`objects` and `questions` in omni_prod/domain_registry.json; the committed file is generated, never hand-written
(AGENTS.md rule 3). A malformed profile fails loudly, naming the domain and the field."""
import shutil
import tempfile
import unittest
from pathlib import Path

from omni_prod import domain_registry as D
from omni_prod import vertical_palettes as VP

GELATO = Path(D.DOCS, 'profiles', 'gelato-shop.md').read_text(encoding='utf-8')
SALON = Path(D.DOCS, 'hair-salon.md').read_text(encoding='utf-8')


def _swap(text, old, new):
    assert old in text, old[:50]
    return text.replace(old, new, 1)


class TheRegistryCarriesProfiles(unittest.TestCase):
    def test_the_committed_registry_is_the_generators_output(self):
        self.assertEqual(D._render(D.build()), D.DATA.read_text(encoding='utf-8'))
        self.assertEqual(D.main(['--check']), 0)

    def test_every_supported_category_has_a_non_empty_profile(self):
        categories = VP.load()['categories']
        self.assertEqual(len(categories), 32)
        for category in categories:
            with self.subTest(category):
                found = D.profile_for(category)
                self.assertIsNotNone(found)
                p = found['profile']
                self.assertTrue(p['typical_sections'])
                self.assertTrue(p['objects'])
                self.assertTrue(p['questions'])
                self.assertFalse(p['verified'])

    def test_the_seven_categories_without_a_domain_read_profile_only_files(self):
        none = sorted(c for c, s in D.CATEGORY_DOMAIN.items() if s is None)
        self.assertEqual(none, sorted(D.CATEGORY_PROFILE_ONLY))
        self.assertEqual(len(none), 7)
        reg = D.load()
        for category in none:
            self.assertIn(reg['category_profiles'][category], reg['profile_only'])
            self.assertIsNone(D.domain_for(category))            # the domain lookup keeps saying "no domain file"

    def test_every_domain_file_has_its_own_profile(self):
        reg = D.load()
        self.assertEqual(len(reg['domains']), 30)
        for slug, d in reg['domains'].items():
            with self.subTest(slug):
                self.assertTrue(d['profile']['typical_sections'] and d['profile']['objects'] and d['profile']['questions'])
                self.assertEqual(D.profile_by_slug(slug)['profile'], d['profile'])

    def test_ice_cream_has_a_profile_though_no_category_reaches_it_yet(self):
        reg = D.load()
        self.assertIn('gelato-shop', reg['profile_only'])
        self.assertNotIn('gelato-shop', reg['category_profiles'].values())
        self.assertEqual(set(D.PROFILE_WITHOUT_CATEGORY), {'gelato-shop'})

    def test_every_profile_is_ordered_consistent_and_never_marked_verified(self):
        reg = D.load()
        every = {s: d['profile'] for s, d in reg['domains'].items()}
        every.update({s: d['profile'] for s, d in reg['profile_only'].items()})
        self.assertEqual(len(every), 38)
        for slug, p in every.items():
            with self.subTest(slug):
                self.assertFalse(p['verified'])
                self.assertEqual([s['n'] for s in p['typical_sections']], list(range(1, len(p['typical_sections']) + 1)))
                self.assertTrue(any(s['level'] == 'must' for s in p['typical_sections']))
                fields = {f'{o["name"]}.{f["name"]}' for o in p['objects'] for f in o['fields']}
                names = {f'section:{s["name"]}' for s in p['typical_sections']}
                for q in p['questions']:
                    self.assertIn(q['fills'], fields | names)
                    self.assertIn(q['source'], D.SOURCES)

    def test_the_ice_cream_profile_holds_what_the_research_found(self):
        p = D.profile_by_slug('gelato-shop')['profile']
        objects = {o['name']: {f['name']: f for f in o['fields']} for o in p['objects']}
        self.assertEqual({'flavour', 'branch', 'order_link'}, set(objects))
        self.assertTrue(objects['flavour']['allergens']['required'])
        self.assertEqual(objects['flavour']['price_by_size']['type'], 'price_map')
        self.assertEqual(objects['branch']['hours']['type'], 'hours_week')
        self.assertIn('motzash', objects['branch']['hours']['note'])
        self.assertIn('kashrut', objects['branch'])
        self.assertIn('accessibility', objects['branch'])
        self.assertEqual(objects['order_link']['provider']['type'], 'enum:wolt/tenbis/site/whatsapp')
        musts = {s['name'] for s in p['typical_sections'] if s['level'] == 'must'}
        self.assertTrue({'Allergens table', 'Order links', 'Accessibility statement'} <= musts)
        self.assertIn('Events cart', {s['name'] for s in p['typical_sections'] if s['level'] == 'premium'})
        self.assertTrue(all(q['source'] == D.SOURCES[0] for q in p['questions']))

    def test_the_cafe_profile_carries_the_research_questions(self):
        p = D.profile_by_slug('cafe-bakery')['profile']
        text = ' '.join(q['question'] for q in p['questions']).lower()
        for word in ('vegan', 'kashrut', 'wolt', 'platters'):
            self.assertIn(word, text)

    def test_an_unknown_category_is_an_error(self):
        with self.assertRaises(D.DomainError):
            D.profile_for('spaceships')
        with self.assertRaises(D.DomainError):
            D.profile_by_slug('spaceships')


class AMalformedProfileFailsLoudly(unittest.TestCase):
    def only(self, text, *words):
        with self.assertRaises(D.DomainError) as ctx:
            D.parse_profile_only(text, 'gelato-shop')
        for w in ('gelato-shop',) + words:
            self.assertIn(w, str(ctx.exception))

    def test_an_unknown_part(self):
        self.only(_swap(GELATO, '### Questions', '### Ideas'), 'unknown part', 'Ideas')

    def test_a_part_twice(self):
        self.only(GELATO + '\n### Questions\n', 'twice')

    def test_a_missing_part(self):
        self.only(GELATO.split('### Questions')[0], 'parts must be exactly')

    def test_an_unknown_level(self):
        self.only(_swap(GELATO, '| must | The visitor wants', '| optional | The visitor wants'), 'level', 'optional')

    def test_an_unknown_field_type(self):
        self.only(_swap(GELATO, '| name | text | yes | The flavour as', '| name | string | yes | The flavour as'),
                  'unknown field type', 'string')

    def test_a_bad_enum(self):
        self.only(_swap(GELATO, 'enum:wolt/tenbis/site/whatsapp', 'enum:wolt'), 'unknown field type')

    def test_a_reference_to_an_unknown_object(self):
        self.only(_swap(GELATO, '| branch | ref:branch |', '| branch | ref:shop |'), 'unknown object', 'shop')

    def test_required_must_be_yes_or_no(self):
        self.only(_swap(GELATO, '| name | text | yes | The flavour as', '| name | text | maybe | The flavour as'), 'required')

    def test_a_field_twice(self):
        self.only(_swap(GELATO, '| description | longtext | no |', '| name | longtext | no |'), 'appears twice')

    def test_a_section_twice(self):
        self.only(_swap(GELATO, '| Allergens table |', '| Flavours with tags and prices |'), 'appears twice')

    def test_section_numbers_must_run_in_order(self):
        self.only(_swap(GELATO, '| 3 | Allergens table', '| 7 | Allergens table'), 'numbers')

    def test_no_must_section(self):
        t = GELATO
        for _ in range(8):
            t = t.replace('| must |', '| premium |')
        self.only(t, 'no typical section is a must')

    def test_a_question_that_fills_nothing(self):
        self.only(_swap(GELATO, '| flavour.tags |', '| flavour.colour |'), 'fills', 'flavour.colour')

    def test_a_question_with_an_unknown_source(self):
        self.only(_swap(GELATO, '| research-2026-12-04 |', '| somewhere |'), 'source', 'somewhere')

    def test_prose_inside_a_part(self):
        self.only(_swap(GELATO, '### Typical sections\n', '### Typical sections\n\nSome free text here.\n'), 'not a table row')

    def test_a_wrong_table_header(self):
        self.only(_swap(GELATO, '| # | Section | Level | Why |', '| # | Section | Importance | Why |'), 'header')

    def test_a_row_with_too_few_cells(self):
        self.only(_swap(GELATO, '| 1 | Hero with the main order action | must |', '| 1 | Hero with the main order action |'),
                  'cells')

    def test_a_profile_only_file_has_one_section_only(self):
        self.only(GELATO + '\n## 1. Objects\n', 'exactly one section')

    def test_a_domain_file_with_a_broken_profile_fails_naming_the_domain(self):
        with self.assertRaises(D.DomainError) as ctx:
            D.parse(_swap(SALON, '| Level |', '| Rank |'), 'hair-salon')
        self.assertIn('hair-salon', str(ctx.exception))
        self.assertIn('header', str(ctx.exception))

    def test_a_domain_file_may_still_omit_the_profile_when_parsed_but_build_refuses_it(self):
        bare = SALON.split('## 12. Site profile')[0]
        self.assertNotIn('profile', D.parse(bare, 'hair-salon'))
        with tempfile.TemporaryDirectory() as tmp:
            for p in D.DOCS.glob('*.md'):
                shutil.copy(p, tmp)
            Path(tmp, 'hair-salon.md').write_text(bare, encoding='utf-8')
            shutil.copytree(D.DOCS / 'profiles', Path(tmp, 'profiles'))
            with self.assertRaises(D.DomainError) as ctx:
                D.build(Path(tmp))
            self.assertIn('hair-salon', str(ctx.exception))
            self.assertIn('Site profile', str(ctx.exception))


class TheGeneratorChecksTheWholeMap(unittest.TestCase):
    def _copy(self, tmp):
        for p in D.DOCS.glob('*.md'):
            shutil.copy(p, tmp)
        shutil.copytree(D.DOCS / 'profiles', Path(tmp, 'profiles'))

    def test_the_full_copy_builds_identically(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._copy(tmp)
            self.assertEqual(D._render(D.build(Path(tmp))), D._render(D.build()))

    def test_a_category_without_its_profile_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._copy(tmp)
            Path(tmp, 'profiles', 'vet-clinic.md').unlink()
            with self.assertRaises(D.DomainError) as ctx:
                D.build(Path(tmp))
            self.assertIn('vets', str(ctx.exception))
            self.assertIn('vet-clinic', str(ctx.exception))

    def test_a_profile_no_category_reaches_and_nobody_declared(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._copy(tmp)
            Path(tmp, 'profiles', 'orphan.md').write_text(GELATO, encoding='utf-8')
            with self.assertRaises(D.DomainError) as ctx:
                D.build(Path(tmp))
            self.assertIn('orphan', str(ctx.exception))

    def test_a_profile_only_file_that_shares_a_domain_slug(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._copy(tmp)
            Path(tmp, 'profiles', 'hair-salon.md').write_text(GELATO, encoding='utf-8')
            with self.assertRaises(D.DomainError) as ctx:
                D.build(Path(tmp))
            self.assertIn('share a slug', str(ctx.exception))

    def test_the_cli_reports_a_broken_profile_and_exits_1(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            self._copy(tmp)
            broken = Path(tmp, 'profiles', 'vet-clinic.md')
            broken.write_text(_swap(broken.read_text(encoding='utf-8'), '| must |', '| optional |'), encoding='utf-8')
            with mock.patch.object(D, 'DOCS', Path(tmp)):
                self.assertEqual(D.main(['--check']), 1)
                self.assertEqual(D.main(['--write']), 1)             # and --write never writes a half-built registry


if __name__ == '__main__':
    unittest.main()
