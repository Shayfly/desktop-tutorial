"""An instruction given to a model must not contradict the checker that judges its output (the owner's order 2026-12-17,
a read-only audit of prompts against gates).

Every test here runs the REAL gate (seam rule): css_guard.check through PageDeveloper.style, test_edit_guard.judge,
plan_floor.enforce, quality_gate.assess_repository, the real RemoteSandboxRepositoryExecutor.execute with the real
sandbox_request_policy, dependency_policy.scan, web_saas_acceptance.acceptance_scope, design_brief.validate. Only the
model's answer is scripted. One negative control per fix: tests/negative_controls/prompt_gate_fixes.json.
"""
import datetime
import json
import unittest
from unittest import mock

from omni_prod import dependency_policy as DP
from omni_prod import plan_floor
from omni_prod import quality_gate as QG
from omni_prod import sandbox_request_policy as SP
from omni_prod import secret_scan
from omni_prod import skills_runtime as SR
from omni_prod import test_edit_guard as TG
from omni_prod import web_saas_acceptance as WA
from omni_prod.autonomous_core import ExecutionReport
from omni_prod.product_spec import ProductSpec
from omni_prod.remote_sandbox import RemoteSandboxConfig, RemoteSandboxRepositoryExecutor
from omni_prod.site_content import art_director as AD
from omni_prod.site_content import css_guard as G
from omni_prod.site_content import design_brief as DB
from omni_prod.site_content import page_developer as PD

SPEC = ProductSpec.from_dict({'title': 'Books', 'summary': 'library', 'stack': ['python'],
                              'requirements': [{'id': 'R1', 'text': 'list books'}],
                              'acceptance': [{'id': 'A1', 'requirement_id': 'R1', 'text': 'list'}]})
MANIFEST = json.dumps({'build': [['python', '-m', 'compileall', '.']],
                       'verify': [{'name': 'unit', 'argv': ['python', '-m', 'pytest', '-q'], 'acceptance_ids': ['A1']}]})


# ---- 7: the stylesheet's whole-page limit ---------------------------------------------------------------------------------
class TheStylesheetLimitIsStatedWholeAndPerGroup(unittest.TestCase):
    """css_guard: GROUP_MAX_CHARS 4,500 per group, MAX_CHARS 10,000 for the assembled sheet of five groups. The prompt said
    only the first, a developer that wrote 4,418 characters per group passed every group check and was refused at assembly
    (too_long, 21,915 characters) with no correction round."""

    @staticmethod
    def filler(n):
        out, i = [], 1
        while sum(map(len, out)) < n - 80:
            out.append('.svc-list li:nth-child(%d){margin-block-start:var(--space-2)}' % i)
            i += 1
        return ''.join(out)

    def run_developer(self, size_of):
        from tests.test_site_crew_design import BRIEF, a_crew_page
        html, spans = a_crew_page()
        seen = []

        def ask(dev, system, user, **kw):
            call = json.loads(user)
            seen.append(call)
            return {'css': self.filler(size_of(call))}
        dev = PD.PageDeveloper(None)
        with mock.patch.object(PD.PageDeveloper, '_ask', ask):
            result = dev.style({'brief': BRIEF, 'pages': {'index.html': html}, 'spans': spans, 'tokens': ['--color-primary']})
        return result, seen

    def test_a_developer_that_follows_the_stated_share_passes_the_real_assembly_gate(self):
        result, seen = self.run_developer(lambda call: call['group_share'])
        self.assertEqual({c['whole_page_character_limit'] for c in seen}, {G.MAX_CHARS})
        self.assertEqual({c['character_limit'] for c in seen}, {G.GROUP_MAX_CHARS})
        self.assertLessEqual(len(PD.assemble(result['css'])), G.MAX_CHARS)
        self.assertLessEqual(len(seen) * seen[0]['group_share'], G.MAX_CHARS)

    def test_the_old_prompt_is_why_five_groups_at_the_group_limit_are_refused_at_assembly(self):
        with self.assertRaises(PD.PageDeveloperInvalid) as caught:
            self.run_developer(lambda call: call['character_limit'] - 82)
        self.assertEqual([p['code'] for p in caught.exception.problems], ['too_long'])

    def test_the_system_prompt_states_the_total_from_the_constant(self):
        self.assertIn(f'{G.MAX_CHARS} characters', PD.SYSTEM)


# ---- 8: what the repairer may do to a test -------------------------------------------------------------------------------
class TheRepairGuidanceAgreesWithTheTestEditGuard(unittest.TestCase):
    FACTS = TG.customer_facts('')
    OLD = 'def test_x(client):\n    body = client.get("/api/items").json()\n    assert body["count"] == 3\n'

    def test_the_guard_allows_an_expected_value_and_refuses_a_rewritten_path(self):
        value = TG.judge(self.OLD, self.OLD.replace('== 3', '== 4'), self.FACTS)
        self.assertTrue(value.allowed, value.reason)
        path = TG.judge(self.OLD, self.OLD.replace('client.get("/api/items")', 'client.get("/api/v2/items")'), self.FACTS)
        self.assertTrue(path.allowed is False, 'the structure of a request is not an expected value')
        structure = TG.judge(self.OLD, self.OLD.replace('.json()\n', '.json()["data"]\n'), self.FACTS)
        self.assertFalse(structure.allowed)

    def test_the_guidance_says_what_the_guard_allows_and_does_not_invite_a_path_edit(self):
        text = SR.guidance_for('repair')
        self.assertNotIn('uses a path/variable that does not exist', text)
        self.assertIn('EXPECTED VALUE', text)
        self.assertIn('reverts every other test edit', text)
        self.assertIn('add it to the application', text)


# ---- 15: the plan floor and the repairer's date instruction ------------------------------------------------------------------
class TheFloorKeepsAFixedDateCorrectedToAPlaceholder(unittest.TestCase):
    TODAY = datetime.date(2026, 12, 19)

    def setUp(self):
        patcher = mock.patch.object(plan_floor, '_today', lambda: self.TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def block(self, date, past='2020-01-01', ref='ref-12345-67-89012'):
        return {'product_family': 'managed_web_saas_v1', 'required_kinds': ['data_create'],
                'personas': [{'id': 'user', 'steps': [
                    {'id': 'S1', 'kind': 'data_create', 'acceptance_ids': ['A1'], 'method': 'POST', 'path': '/api/bookings',
                     'json': {'name': 'Dana', 'date': date, 'ref': ref}, 'expect_status': 201},
                    {'id': 'S2', 'kind': 'data_create', 'acceptance_ids': ['A1'], 'method': 'POST', 'path': '/api/bookings',
                     'json': {'name': 'Dana', 'date': past}, 'expect_status': 400}]}]}

    def repo(self, block):
        return {'.omni/project.json': json.dumps({'web_saas_acceptance': block}), 'app.py': 'x = 1\n'}

    S1 = ['step S1 (POST /api/bookings -> 201)']
    S2 = ['step S2 (POST /api/bookings -> 400)']

    def test_a_fixed_date_written_as_a_placeholder_on_the_same_side_of_today_is_kept(self):
        floor = self.block('2027-01-05')                                         # a future date and a past date
        fixed = self.block('${date_plus_7}', past='${date_minus_1}')
        restored, lost = plan_floor.enforce(self.repo(fixed), floor)
        self.assertEqual(lost, [])
        self.assertEqual(plan_floor.plan_block(restored), fixed)
        self.assertEqual(plan_floor.weakened(self.block('2026-12-19', past='2026-12-18'),
                                             self.block('${today}', past='${today}')), [])

    def test_a_weakening_is_still_restored(self):
        floor = self.block('2027-01-05')
        cut = self.block('${date_plus_7}', past='${date_minus_1}')
        cut['personas'][0]['steps'][1]['expect_status'] = 201                       # S2 now "accepted"
        self.assertEqual(plan_floor.weakened(floor, cut), self.S2)
        gone = self.block('${date_plus_7}', past='${date_minus_1}')
        del gone['personas'][0]['steps'][1]
        restored, lost = plan_floor.enforce(self.repo(gone), floor)
        self.assertEqual(lost, self.S2)
        self.assertEqual(plan_floor.plan_block(restored), floor)

    def test_a_placeholder_of_the_floor_stays_that_exact_placeholder(self):
        floor = self.block('${date_plus_120}')
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_minus_1}')), self.S1)
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_plus_121}')), self.S1)
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_plus_120}')), [])

    def test_a_fixed_date_may_not_cross_today(self):
        floor = self.block('2027-01-05', past='2020-01-01')
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_minus_3}')), self.S1)     # future became past
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_plus_7}', past='${date_plus_400}')), self.S2)
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_plus_7}', past='${today}')), [])

    def test_one_date_for_another_a_pinned_placeholder_and_another_field_are_refused(self):
        floor = self.block('2027-01-05')
        self.assertEqual(plan_floor.weakened(floor, self.block('2027-03-09')), self.S1)
        self.assertEqual(plan_floor.weakened(self.block('${today}'), self.block('2026-12-19')), self.S1)
        other = self.block('${date_plus_7}')
        other['personas'][0]['steps'][0]['json']['name'] = 'someone else'
        self.assertEqual(plan_floor.weakened(floor, other), self.S1)

    def test_a_run_of_digits_that_only_looks_like_a_date_is_not_one(self):
        floor = self.block('${date_plus_7}', ref='ref-12345-67-89012')
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_plus_7}', ref='ref-1${today}012')), self.S1)
        self.assertEqual(plan_floor.weakened(floor, self.block('${date_plus_7}', ref='ref-12345-67-89012')), [])


# ---- 16: the secret blocker and sign-in tests ---------------------------------------------------------------------------------
class TheSecretBlockerNamesTheFileAndTheTestPasswordPasses(unittest.TestCase):
    APP = 'import os\nSECRET_KEY = os.environ.get("K", "")\n'
    TEST = 'from app import login\n\ndef test_login():\n    assert login(email="a@b.co", password="Passw0rd!x")\n'

    def assess(self, repo):
        base = {'.omni/project.json': MANIFEST, 'README.md': '# x', 'requirements.txt': ''}
        return QG.assess_repository(spec=SPEC, repository={**base, **repo})

    def test_a_sign_in_test_password_is_not_a_blocker_and_the_platform_scanner_agrees(self):
        self.assertEqual(secret_scan.scan_text(self.TEST, path='tests/test_login.py'), [])
        q = self.assess({'app.py': self.APP, 'tests/test_login.py': self.TEST})
        self.assertFalse([b for b in q.blockers if 'secret' in b], q.blockers)

    def test_the_same_password_in_application_code_is_a_blocker_that_names_file_and_line(self):
        q = self.assess({'app.py': 'import os\nADMIN_PASSWORD = "Passw0rd!x"\n'})
        self.assertEqual([b for b in q.blockers if 'secret' in b], ['possible hard-coded secret in app.py:2'])

    def test_a_token_shaped_value_in_a_test_is_still_a_blocker(self):
        leaked = 'def test_x():\n    api_key = "AbCdEfGhIjKlMnOp1234"\n    assert api_key\n'
        q = self.assess({'app.py': self.APP, 'tests/test_x.py': leaked})
        self.assertEqual([b for b in q.blockers if 'secret' in b], ['possible hard-coded secret in tests/test_x.py:2'])

    def test_a_long_or_token_shaped_credential_in_a_test_file_is_still_a_blocker_in_every_form(self):
        forms = {'db password': 'DB_PASSWORD = "R3alProdPassw0rd2026xyzQ"',
                 'google key': 'GOOGLE_API_KEY = "AIza' + 'SyA1B2c3D4e5F6g7H8i9J0kLmNoPqRsTuV' + '"',
                 'stripe key': 'STRIPE_API_KEY = "sk_live_' + '4eC39HqLyjWDarjtT1zdp7dc' + '"',
                 'jwt token': 'AUTH_TOKEN = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcDEF123456"',
                 'special password': 'password = "Xk9#mQ2$vL8@pR4!zT7&"',
                 'sixteen characters': 'password = "Xk9#mQ2$vL8@pR4!"'}
        for name, line in forms.items():
            for path in ('tests/test_app.py', 'app/config.py'):
                with self.subTest(form=name, path=path):
                    q = self.assess({path: f'import os\n{line}\n'})
                    self.assertEqual([b for b in q.blockers if 'secret' in b], [f'possible hard-coded secret in {path}:2'])
        short = self.assess({'tests/test_app.py': 'import os\nPASSWORD = "Passw0rd!x1234"\n'})        # 14 characters
        self.assertFalse([b for b in short.blockers if 'secret' in b])

    def test_the_generator_is_told_the_limit_the_gate_uses(self):
        text = SR.guidance_for('generator')
        self.assertIn('fewer than 16 characters', text)
        self.assertEqual(secret_scan.scan_text('password = "' + 'a1B2' * 3 + '123"'), [])        # 15 characters: not a secret
        self.assertTrue(secret_scan.scan_text('password = "' + 'a1B2' * 4 + '"'))                # 16: a secret


# ---- 17: a file the sandbox refuses ----------------------------------------------------------------------------------------------
class AFileTheSandboxRefusesIsARepairableFailure(unittest.TestCase):
    def executor(self):
        calls = []

        def never(req, timeout=None):
            calls.append(req)
            raise AssertionError('a refused repository must not reach the runner')
        return RemoteSandboxRepositoryExecutor(RemoteSandboxConfig('http://sandbox.invalid', 'x' * 40), urlopen=never), calls

    def test_auth_credentials_py_names_the_path_and_the_rule_and_no_exception_ends_the_build(self):
        repo = {'.omni/project.json': MANIFEST, 'app.py': 'x = 1\n', 'auth/credentials.py': 'USERS = {}\n',
                'tests/test_app.py': 'def test_x():\n    assert True\n'}
        executor, calls = self.executor()
        report = executor.execute(repository=repo, spec=SPEC)
        self.assertIsInstance(report, ExecutionReport)
        self.assertFalse(report.passed)
        self.assertEqual(calls, [])
        failure = report.failures[0]
        self.assertTrue(failure.message.startswith('sandbox refused the repository: auth/credentials.py'), failure.message)
        self.assertIn('private or generated files not allowed', failure.message)
        self.assertIn('auth_store.py', failure.evidence)

    def test_a_request_that_is_too_large_is_not_called_a_refused_file(self):
        repo = {'.omni/project.json': MANIFEST, 'app.py': 'x = 1\n', 'tests/test_app.py': 'def test_x():\n    assert True\n'}
        executor, calls = self.executor()
        with mock.patch('omni_prod.remote_sandbox.MAX_BODY_BYTES', 10):
            report = executor.execute(repository=repo, spec=SPEC)
        self.assertFalse(report.passed)
        self.assertEqual(calls, [])
        self.assertTrue(report.failures[0].message.startswith('sandbox refused the request: serialized'), report.failures[0].message)
        self.assertNotIn('repository', report.failures[0].message)

    def test_every_example_the_prompt_names_is_really_refused_and_the_allowed_ones_are_not(self):
        for name in SP.PRIVATE_FILE_EXAMPLES:
            with self.subTest(name=name), self.assertRaises(SP.SandboxRequestRejected):
                SP.validate_snapshot({name: 'x'})
        for name in SP.ALLOWED_ENV_FILES:
            with self.subTest(name=name):
                SP.validate_snapshot({name: 'x'})
        for part in ('.venv', '.config', 'node_modules', '__pycache__'):
            with self.subTest(part=part), self.assertRaises(SP.SandboxRequestRejected):
                SP.validate_snapshot({f'src/{part}/a.py': 'x'})
        text = SP.rules_for_generator()
        for part in ('.venv', 'node_modules', 'credentials', '.pem', str(SP.MAX_TREE_DEPTH), str(SP.MAX_PATH_BYTES)):
            self.assertIn(part, text)

    def test_the_generator_and_repair_prompts_carry_the_rules(self):
        self.assertIn(SP.rules_for_generator().strip(), DP.GENERATION_CONSTRAINTS)


# ---- 9: the art director's shape and bounds ---------------------------------------------------------------------------------------
class TheArtDirectorIsToldTheBoundsTheValidatorChecks(unittest.TestCase):
    def payloads(self):
        from types import SimpleNamespace as NS
        route = NS(contract={'tokens': {'--color-primary': '#1e3a5f', '--color-bg': '#ffffff', '--color-text': '#14202e',
                                        '--font-display': 'Frank Ruhl Libre', '--font-family': 'Assistant'},
                             'dropped': {'accent': '#8a5a2b'}}, direction='formal', placement='beside', order=None)
        sheet = NS(for_model=lambda: {'customer_text': 'x'})
        return {'library': AD.build_payload(route, sheet, {'hero': 'required'}, locked=None, script='hebrew'),
                'code': AD.build_code_payload(sheet, start={}, locked=None, script='hebrew', screens=None),
                'game': AD.build_game_payload('customer words here', locked={}, colour_words=None, script='hebrew')}

    def test_every_shape_example_shows_as_many_not_items_as_the_validator_wants(self):
        for name, payload in self.payloads().items():
            with self.subTest(profile=name):
                self.assertGreaterEqual(len(payload['shape']['not']), DB.NOT_ITEMS[0])
                self.assertLessEqual(len(payload['shape']['not']), DB.NOT_ITEMS[1])

    def test_the_real_validator_refuses_one_not_item(self):
        from tests.test_site_crew_brief import check, good_brief
        self.assertEqual(check(good_brief()), [])
        self.assertEqual({p['code'] for p in check(good_brief(**{'not': ['לא אתר עם פטישים ומאזניים']}))}, {'SCHEMA_SHAPE'})

    def test_the_library_and_code_payloads_state_the_validators_own_bounds(self):
        payloads = self.payloads()
        for name, library in (('library', True), ('code', False)):
            limits = payloads[name]['limits']
            self.assertEqual(limits, AD.brief_limits(library=library))
            self.assertEqual(limits['not_items'], list(DB.NOT_ITEMS))
            self.assertEqual(limits['characters']['idea'], list(DB.IDEA))
            self.assertEqual(limits['characters']['voice'], list(DB.VOICE))
            self.assertEqual(limits['min_contrast']['ink_on_background'], 7.0)
            self.assertEqual('max_sections' in limits, library)
        self.assertEqual(payloads['library']['limits']['max_sections'], DB.MAX_SECTIONS)
        self.assertEqual(payloads['library']['limits']['direction_rules'], ['elegant needs layout.hero "split"'])


# ---- 10, 19, 20: the generator's prompt and the dependency / acceptance gates ---------------------------------------------
class TheGeneratorPromptAgreesWithThePolicies(unittest.TestCase):
    def test_a_node_runtime_is_refused_by_the_policy_and_the_prompt_does_not_offer_it(self):
        from omni_prod.autonomous_agents import _GENERATOR_SYSTEM
        found = DP.scan({'.omni/project.json': json.dumps({'runtime': 'node:20-slim'}), 'app.py': 'x = 1\n'})
        self.assertEqual([f.name for f in found], ['node'])
        self.assertEqual(DP.scan({'.omni/project.json': json.dumps({'runtime': DP.GENERATED_RUNTIME}), 'app.py': 'x = 1\n'}), ())
        self.assertIn(f'"runtime": "{DP.GENERATED_RUNTIME}" (the only runtime', _GENERATOR_SYSTEM)
        self.assertNotIn('"python:3.11-slim" or "node:20-slim"', _GENERATOR_SYSTEM)

    def test_the_quality_advice_does_not_put_pytest_in_requirements_txt(self):
        found = DP.scan({'requirements.txt': 'pytest==8.3.5\n', 'app.py': 'x = 1\n'})
        self.assertEqual([(f.name, f.source) for f in found], [('pytest', 'requirements.txt')])
        self.assertEqual(DP.scan({'requirements.txt': '', 'requirements-test.txt': 'pytest==8.3.5\n', 'app.py': 'x = 1\n'}), ())
        advice = QG._DIMENSION_GUIDANCE['maintainability']
        self.assertIn('never list pytest', advice)
        self.assertIn('requirements-test.txt', advice)

    def test_the_words_that_make_update_and_delete_mandatory_are_stated_from_the_gates_own_lists(self):
        from omni_prod.autonomous_agents import _GENERATOR_SYSTEM
        text = WA.scope_rule_text()
        self.assertIn(text, _GENERATOR_SYSTEM)
        for word in ('status', 'done', 'cancel', 'delete'):
            self.assertIn(word, text)
        floor, waived = WA.acceptance_scope({'prompt': 'a todo list where a task can be marked done', 'user_roles': ['user']})
        self.assertIn('data_update', floor)
        floor, waived = WA.acceptance_scope({'prompt': 'a guest book that lists entries', 'user_roles': ['user']})
        self.assertIn('data_update', waived)
        self.assertIn('data_delete', waived)


if __name__ == '__main__':
    unittest.main()
