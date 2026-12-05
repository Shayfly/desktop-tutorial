"""Site profiles (the site-level plan, section 7 layer A, 2026-12-04): every domain file ends with `## 12. Site profile`
and the sectors without a domain file have a profile-only file. The generator turns them into `typical_sections`,
`objects` and `questions` in omni_prod/domain_registry.json; the committed file is generated, never hand-written
(AGENTS.md rule 3). A malformed profile fails loudly, naming the domain and the field."""
import ast
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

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

    def test_the_ice_cream_profile_holds_what_the_snippets_said(self):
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
        self.assertTrue(all(q['source'] == 'snippet-no-url' for q in p['questions']))

    def test_the_cafe_profile_carries_the_snippet_questions(self):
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
        self.only(_swap(GELATO, '| snippet-no-url |', '| somewhere |'), 'source', 'somewhere')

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


def _section_12(extra=''):
    return '\n## 12. Site profile\n' + extra


class ADuplicateHeadingOrRowFailsLoudly(unittest.TestCase):
    """Review of #668, S1 and N1: a repeated heading used to keep the last body and drop the first; an empty row or a
    row of dashes was skipped like a separator."""

    def fails(self, call, *words):
        with self.assertRaises(D.DomainError) as ctx:
            call()
        for w in words:
            self.assertIn(w, str(ctx.exception))

    def test_a_second_site_profile_in_a_domain_file(self):
        self.fails(lambda: D.parse(SALON + _section_12('\n### Typical sections\n'), 'hair-salon'),
                   'hair-salon.md', '12. Site profile', 'twice')

    def test_a_second_site_profile_in_a_profile_only_file(self):
        self.fails(lambda: D.parse_profile_only(GELATO + _section_12(), 'gelato-shop'),
                   'gelato-shop.md', '12. Site profile', 'twice')

    def test_any_repeated_heading_fails_not_only_section_12(self):
        self.fails(lambda: D.parse(SALON + '\n## 7. Legal\nother\n', 'hair-salon'), 'hair-salon.md', '7. Legal', 'twice')
        self.fails(lambda: D._sections('## 1. A\nx\n## 1. A\ny\n', 'f.md'), 'f.md', '1. A')

    def test_a_row_of_empty_cells(self):
        self.fails(lambda: D.parse_profile_only(_swap(GELATO, '| 1 | Hero with', '|  |  |  |  |\n| 1 | Hero with'),
                                                'gelato-shop'), 'gelato-shop', 'empty or dash-only')

    def test_a_row_of_dashes_after_the_separator(self):
        self.fails(lambda: D.parse_profile_only(_swap(GELATO, '| 1 | Hero with', '| - | - | - | - |\n| 1 | Hero with'),
                                                'gelato-shop'), 'empty or dash-only')

    def test_a_second_separator_row(self):
        self.fails(lambda: D.parse_profile_only(_swap(GELATO, '| 1 | Hero with', '|---|---|---|---|\n| 1 | Hero with'),
                                                'gelato-shop'), 'empty or dash-only')

    def test_a_table_without_its_separator_row(self):
        self.fails(lambda: D.parse_profile_only(_swap(GELATO, '| # | Section | Level | Why | When |\n|---|---|---|---|---|\n',
                                                      '| # | Section | Level | Why | When |\n'), 'gelato-shop'),
                   'separator row')

    def test_a_malformed_separator_cell(self):
        self.fails(lambda: D.parse_profile_only(_swap(GELATO, '|---|---|---|---|---|', '|---|--|---|---|---|'),
                                                'gelato-shop'), 'separator row')


class ATypicalSectionMayCarryACondition(unittest.TestCase):
    """Review of #668, S3: a `must` that applies only to some businesses (kashrut, a table reservation) says so in the
    optional `When` column. Parsed, validated, exposed; no reader uses it yet."""

    def test_every_section_carries_when_and_it_is_a_known_condition_or_none(self):
        reg = D.load()
        every = [d['profile'] for d in reg['domains'].values()] + [d['profile'] for d in reg['profile_only'].values()]
        self.assertEqual(len(every), 38)
        for p in every:
            for sec in p['typical_sections']:
                self.assertIn('when', sec)
                self.assertTrue(sec['when'] is None or sec['when'] in D.CONDITIONS)

    def test_the_kashrut_sections_apply_only_to_a_kosher_business(self):
        for slug in ('butcher-deli', 'cafe-bakery', 'food-stall', 'restaurant', 'catering', 'gelato-shop'):
            with self.subTest(slug):
                sec = {s['name']: s for s in D.profile_by_slug(slug)['profile']['typical_sections']}['Kashrut']
                self.assertEqual((sec['level'], sec['when']), ('must', 'kosher'))

    def test_the_parser_reads_the_condition_of_a_row(self):
        sections = {x['name']: x for x in D.parse_profile_only(GELATO, 'gelato-shop')['profile']['typical_sections']}
        self.assertEqual(sections['Kashrut']['when'], 'kosher')
        self.assertIsNone(sections['Allergens table']['when'])

    def test_the_table_reservation_of_a_cafe_and_a_restaurant_needs_seats(self):
        for slug in ('cafe-bakery', 'restaurant'):
            sec = {s['name']: s for s in D.profile_by_slug(slug)['profile']['typical_sections']}['Table reservation']
            self.assertEqual(sec['when'], 'seated_service')

    def test_a_table_without_the_column_means_no_condition(self):
        # only the typical-sections rows had a fifth cell; drop it there, leave the other tables alone
        out, in_sections = [], False
        for line in GELATO.splitlines():
            if line.startswith('### '):
                in_sections = line == '### Typical sections'
            if in_sections and line.startswith('|'):
                cells = line.strip().strip('|').split('|')
                line = '|' + '|'.join(cells[:4]) + '|'
            out.append(line)
        p = D.parse_profile_only('\n'.join(out), 'gelato-shop')['profile']
        self.assertTrue(all(s['when'] is None for s in p['typical_sections']))

    def test_an_unknown_condition_is_an_error_naming_the_section(self):
        with self.assertRaises(D.DomainError) as ctx:
            D.parse_profile_only(_swap(GELATO, '| kosher |', '| halal |'), 'gelato-shop')
        for w in ('gelato-shop', 'Kashrut', 'halal', 'condition'):
            self.assertIn(w, str(ctx.exception))

    def test_a_condition_cell_missing_from_a_row_is_an_error(self):
        with self.assertRaises(D.DomainError) as ctx:
            D.parse_profile_only(_swap(GELATO, '| kosher |', '|'), 'gelato-shop')
        self.assertIn('cells', str(ctx.exception))


class ANoCustomerReaderTakesAProfile(unittest.TestCase):
    """Review of #668, S2: profiles are unverified drafts. Until layer B marks them "assumed", nothing but the registry
    module may read them: no other module of omni_prod names profile_for or profile_by_slug."""
    GUARDED = ('profile_for', 'profile_by_slug')

    @classmethod
    def callers(cls, source: str) -> list[str]:
        found = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Name) and node.id in cls.GUARDED:
                found.append(node.id)
            elif isinstance(node, ast.Attribute) and node.attr in cls.GUARDED:
                found.append(node.attr)
            elif isinstance(node, ast.ImportFrom):
                found += [a.name for a in node.names if a.name in cls.GUARDED]
            elif isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in cls.GUARDED:
                found.append(node.value)                 # getattr(module, 'profile_for')
        return found

    @staticmethod
    def key_reads(source: str) -> list[str]:
        """`x['profile']` and `x.get('profile')` in a module that reads the domain registry (review of #668, SF3: a
        profile read through a domain record, not through profile_for)."""
        if 'domain_registry' not in source:
            return []
        found = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant) and node.slice.value == 'profile':
                found.append("['profile']")
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'get'
                  and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 'profile'):
                found.append(".get('profile')")
        return found

    def test_the_scanner_sees_a_profile_key_read(self):
        self.assertTrue(self.key_reads("from .domain_registry import domain_for\nx = domain_for(c)['profile']"))
        self.assertTrue(self.key_reads("import domain_registry\nx = d.get('profile')"))
        self.assertEqual(self.key_reads("x = d['profile']"), [])                 # a module that never reads the registry

    @staticmethod
    def whole_registry_reads(source: str) -> list[str]:
        """`domain_registry.load()` (a whole record, profile included, can then reach a prompt): through an alias of the
        module or `from ... import load`. Review of #670, N1."""
        if 'domain_registry' not in source:
            return []
        tree, aliases, found = ast.parse(source), {'domain_registry'}, []
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for a in node.names:
                    if a.name == 'domain_registry' or a.name.endswith('.domain_registry'):
                        aliases.add(a.asname or a.name.split('.')[-1])
                    if isinstance(node, ast.ImportFrom) and (node.module or '').endswith('domain_registry') and a.name == 'load':
                        found.append('from domain_registry import load')
        for node in ast.walk(tree):
            if (isinstance(node, ast.Attribute) and node.attr == 'load' and isinstance(node.value, ast.Name)
                    and node.value.id in aliases):
                found.append(f'{node.value.id}.load')
        return found

    def test_the_scanner_sees_a_whole_registry_read(self):
        self.assertTrue(self.whole_registry_reads('from ..domain_registry import domain_for, load\nx = load()'))
        self.assertTrue(self.whole_registry_reads('from . import domain_registry as DR\nx = DR.load()'))
        self.assertTrue(self.whole_registry_reads('import omni_prod.domain_registry as R\nx = R.load()'))
        self.assertEqual(self.whole_registry_reads('from . import domain_registry as DR\nx = DR.domain_for(c)'), [])

    def test_only_the_registry_and_page_requirements_read_the_whole_registry(self):
        """page_requirements reads mandatory-fact rows only (checked against required_fields.json at import)."""
        root = Path(D.__file__).parent
        offenders = {str(p.relative_to(root)): self.whole_registry_reads(p.read_text(encoding='utf-8'))
                     for p in sorted(root.rglob('*.py')) if p.name not in ('domain_registry.py', 'page_requirements.py')}
        self.assertEqual({k: v for k, v in offenders.items() if v}, {})

    def test_no_module_reads_a_profile_key_of_a_domain_record(self):
        root = Path(D.__file__).parent
        offenders = {str(p.relative_to(root)): self.key_reads(p.read_text(encoding='utf-8'))
                     for p in sorted(root.rglob('*.py')) if p.name != 'domain_registry.py'}
        self.assertEqual({k: v for k, v in offenders.items() if v}, {})

    def test_the_scanner_sees_every_way_of_naming_them(self):
        for src in ('profile_for(c)', 'DR.profile_by_slug(s)', 'from .domain_registry import profile_for',
                    'getattr(DR, "profile_for")', 'import x\nf = x.profile_for'):
            with self.subTest(src):
                self.assertTrue(self.callers(src), src)
        self.assertEqual(self.callers('domain_for(c)\nprofiles = 1'), [])

    def test_only_domain_registry_names_them(self):
        root = Path(D.__file__).parent
        files = [p for p in sorted(root.rglob('*.py')) if p.name != 'domain_registry.py']
        self.assertGreater(len(files), 100)
        offenders = {str(p.relative_to(root)): self.callers(p.read_text(encoding='utf-8')) for p in files}
        self.assertEqual({k: v for k, v in offenders.items() if v}, {})


class TheProvenanceIsHonest(unittest.TestCase):
    """Review of #668, S4 and SF1: the 2026-12-04 research kept no URL. A question that came from its search snippets
    says `snippet-no-url`; one from the author's knowledge says `author`; neither cites a source."""
    SNIPPET_QUESTIONS = {'beauty-cosmetics': 5, 'cafe-bakery': 11, 'clinic': 5, 'fitness-trainer': 5, 'gelato-shop': 15,
                         'hair-salon': 6, 'lawyer': 5, 'real-estate-agent': 5, 'restaurant': 8}

    def profiles(self):
        reg = D.load()
        every = {s: d['profile'] for s, d in reg['domains'].items()}
        every.update({s: d['profile'] for s, d in reg['profile_only'].items()})
        return every

    def test_the_snippet_questions_keep_their_label_and_the_rest_are_the_authors(self):
        counts = {slug: sum(q['source'] == 'snippet-no-url' for q in p['questions']) for slug, p in self.profiles().items()}
        self.assertEqual({k: v for k, v in counts.items() if v}, self.SNIPPET_QUESTIONS)      # 65, as main recorded
        self.assertEqual(D.SOURCES, ('snippet-no-url', 'author'))
        for slug, p in self.profiles().items():
            for q in p['questions']:
                self.assertIn(q['source'], D.SOURCES, slug)

    def test_a_file_with_snippet_questions_says_what_the_label_means(self):
        for slug in self.SNIPPET_QUESTIONS:
            path = D.DOCS / f'{slug}.md' if (D.DOCS / f'{slug}.md').exists() else D.DOCS / 'profiles' / f'{slug}.md'
            text = path.read_text(encoding='utf-8')
            with self.subTest(slug):
                self.assertIn('snippet-no-url', text.split('### Typical sections')[0])
                self.assertRegex(text.split('### Typical sections')[0], r'URL was not kept|no URL was kept')

    def test_the_old_research_label_is_refused(self):
        with self.assertRaises(D.DomainError) as ctx:
            D.parse_profile_only(_swap(GELATO, '| snippet-no-url |', '| research-2026-12-04 |'), 'gelato-shop')
        self.assertIn('research-2026-12-04', str(ctx.exception))

    def test_no_profile_text_in_the_docs_still_carries_the_old_label(self):
        for p in D.DOCS.rglob('*.md'):
            self.assertNotIn('research-2026-12-04', p.read_text(encoding='utf-8'), str(p))

    def test_no_typical_section_repeats_a_known_unsourced_claim(self):
        """Review of #668, SF2: claims taken from search snippets that the repository cannot show."""
        for path in D.DOCS.rglob('*.md'):
            text = path.read_text(encoding='utf-8')
            if '### Typical sections' not in text:
                continue
            table = text.split('### Typical sections')[1].split('### Objects')[0]
            for claim in ('150+', '1,500', 'Pints of the Month', 'dated, versioned PDF', 'One large chain', 'Several chains',
                          'One reference', 'one reference', 'one chain', 'on dry ice'):
                self.assertNotIn(claim, table, f'{path.name}: {claim}')


class TheRegistryIsParsedOncePerFileVersion(unittest.TestCase):
    """Review of #668, N5: load() read and parsed 580 KB on every intake and build lookup."""

    def test_a_second_load_does_not_read_the_file_again(self):
        D.load()
        with mock.patch.object(D.json, 'loads', side_effect=AssertionError('parsed again')):
            D.load()
            D.domain_for('hair_salons')
            D.profile_for('hair_salons')

    def test_a_changed_file_is_read_again(self):
        data = json.loads(D.DATA.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as tmp:
            edited = Path(tmp, 'domain_registry.json')
            with mock.patch.object(D, 'DATA', edited):
                data['_about'] = 'first'
                edited.write_text(json.dumps(data), encoding='utf-8')
                self.assertEqual(D.load()['_about'], 'first')
                data['_about'] = 'second version'               # the same path, new content
                edited.write_text(json.dumps(data), encoding='utf-8')
                self.assertEqual(D.load()['_about'], 'second version')
        self.assertNotIn(D.load()['_about'], ('first', 'second version'))

    def test_a_domain_for_record_a_caller_changes_does_not_change_the_registry(self):
        record = D.domain_for('hair_salons')
        record['mandatory_facts'].clear()
        record['name'] = 'mutated'
        again = D.domain_for('hair_salons')
        self.assertTrue(again['mandatory_facts'])
        self.assertNotEqual(again['name'], 'mutated')

    def test_a_domain_by_slug_record_a_caller_changes_does_not_change_the_registry(self):
        record = D.domain_by_slug('hair-salon')
        record['terms'].clear()
        record['legal']['groups'].clear()
        again = D.domain_by_slug('hair-salon')
        self.assertTrue(again['terms'] and again['legal']['groups'])

    def test_a_profile_for_record_a_caller_changes_does_not_change_the_registry(self):
        prof = D.profile_for('hair_salons')
        prof['profile']['questions'].clear()
        self.assertTrue(D.profile_for('hair_salons')['profile']['questions'])

    def test_a_profile_by_slug_record_of_a_domain_a_caller_changes_does_not_change_the_registry(self):
        D.profile_by_slug('hair-salon')['profile']['questions'].clear()
        self.assertTrue(D.profile_by_slug('hair-salon')['profile']['questions'])

    def test_a_profile_by_slug_record_of_a_profile_only_file_is_a_copy_too(self):
        got = D.profile_by_slug('vet-clinic')
        got['profile']['questions'].clear()
        got['name'] = 'mutated'
        again = D.profile_by_slug('vet-clinic')
        self.assertTrue(again['profile']['questions'])
        self.assertNotEqual(again['name'], 'mutated')


class ADomainLookupNeverCarriesTheProfile(unittest.TestCase):
    """Review of #668, SF3: production calls domain_for and domain_by_slug. The profiles are unverified drafts and only
    profile_for and profile_by_slug return them, so reading a domain gives no way to a profile."""

    def test_domain_for_has_no_profile_for_any_category(self):
        for category in D.CATEGORY_DOMAIN:
            if D.CATEGORY_DOMAIN[category] is None:
                continue
            with self.subTest(category):
                record = D.domain_for(category)
                self.assertNotIn('profile', record)
                self.assertTrue(record['mandatory_facts'] and record['legal'])        # the rest of the record is intact

    def test_domain_by_slug_has_no_profile_for_any_domain(self):
        for slug in D.load()['domains']:
            with self.subTest(slug):
                record = D.domain_by_slug(slug)
                self.assertNotIn('profile', record)
                self.assertEqual(set(record), set(D.load()['domains'][slug]) - {'profile'})

    def test_the_profile_lookups_still_return_it(self):
        self.assertTrue(D.profile_by_slug('hair-salon')['profile']['questions'])
        self.assertTrue(D.profile_for('hair_salons')['profile']['questions'])


class TheCliNamesTheProfileOnlyFiles(unittest.TestCase):
    def test_check_says_how_many_profile_only_files_it_found(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(D.main(['--check']), 0)
        self.assertIn('30 domains and 8 profile-only files', out.getvalue())


if __name__ == '__main__':
    unittest.main()
