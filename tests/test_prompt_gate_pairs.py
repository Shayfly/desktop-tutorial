"""A prompt and the gate that judges what it asks for must agree (owner's order 2026-12-17; inbox/016 process).

15 builds since 2026-11-17 failed because the text given to a model contradicted the checker that judged its answer, and each
was closed by a one-off control after production showed it. tests/prompt_gate_pairs.py registers each prompt with its REAL gate
(the seam rule: no permissive double); tests/prompt_gate_kit.py holds the checks. This file runs every check of every pair, and
the coverage scan: a module that owns a prompt must be in a pair or be excused with a reason (the scan of
scripts/ci_test_coverage.py applied to prompts). It is collected by the general job, which runs `python -m pytest` with no paths.

Mutations: tests/negative_controls/prompt_gate_pairs.json."""
import ast
import re
import unittest
from pathlib import Path

from tests import prompt_gate_pairs as REG
from tests.prompt_gate_kit import LIMIT, stale_excuses, unclaimed_limits

ROOT = Path(__file__).resolve().parents[1]
_SYSTEM_NAME = re.compile(r'^_?[A-Z0-9_]*SYSTEM[A-Z0-9_]*$')


def prompt_owners(root: Path = ROOT) -> set[str]:
    """Every module of omni_prod with a module-level *SYSTEM* constant, or a call with an inline `system=` text: the modules that
    hand a model its instructions. A parameter passed through (`system=system`) is plumbing, not an owner."""
    owners = set()
    for path in sorted((root / 'omni_prod').rglob('*.py')):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        named = any(isinstance(t, ast.Name) and _SYSTEM_NAME.match(t.id)
                    for node in tree.body for t in (node.targets if isinstance(node, ast.Assign) else
                                                   [node.target] if isinstance(node, ast.AnnAssign) else []))
        inline = any(isinstance(n, ast.Call) and any(kw.arg == 'system' and isinstance(kw.value, (ast.Constant, ast.JoinedStr, ast.BinOp))
                                                     for kw in n.keywords) for n in ast.walk(tree))
        if named or inline:
            owners.add('.'.join(path.relative_to(root).with_suffix('').parts))
    return owners


class EveryPairAgrees(unittest.TestCase):
    def agree(self, pair):
        for check in pair.checks:
            with self.subTest(pair=pair.name, check=f'{check.kind}: {check.what}'):
                check.run(pair.text(check.prompt) if check.prompt else '')

    def test_the_pairs_have_distinct_keys_and_each_runs_as_its_own_test(self):
        keys = [p.key for p in REG.PAIRS]
        self.assertEqual(len(keys), len(set(keys)))
        for key in keys:
            self.assertTrue(hasattr(self, f'test_pair_{key}'), f'no test runs the pair {key!r}')

    def test_every_pair_has_checks_and_every_check_names_a_prompt_the_pair_has(self):
        for pair in REG.PAIRS:
            with self.subTest(pair=pair.name):
                self.assertTrue(pair.checks, 'a pair with no check compares nothing')
                self.assertTrue(pair.prompts or pair.modules == (), 'a pair has a prompt')
                for check in pair.checks:
                    if check.prompt:
                        self.assertIn(check.prompt, pair.prompts, f'{check.what}: no such prompt')

    def test_the_registry_covers_every_kind_of_check(self):
        kinds = {c.kind for p in REG.PAIRS for c in p.checks}
        self.assertLessEqual({'limit', 'handles', 'examples', 'phrases', 'keys', 'corpus', 'messages'}, kinds)

    def test_every_limit_the_prompt_states_is_checked_or_excused(self):
        for pair in REG.PAIRS:
            for label in pair.prompts:
                with self.subTest(pair=pair.name, prompt=label):
                    self.assertEqual(unclaimed_limits(pair, label), [],
                                     'a number next to a limit word that no check reads: add a Number/Max/Min/Range check, or excuse '
                                     'it in the pair\'s `unclaimed` with the reason there is no gate to read')

    def test_an_excuse_that_no_longer_matches_the_prompt_is_removed(self):
        for pair in REG.PAIRS:
            with self.subTest(pair=pair.name):
                self.assertEqual(stale_excuses(pair), [])
                for _label, _text, reason in pair.unclaimed:
                    self.assertGreaterEqual(len(reason.strip()), 20, 'an excuse says why')

    def test_the_limit_scan_reads_english_and_hebrew_limit_words(self):
        found = [m.group(0) for m in LIMIT.finditer('at most 12 edits; 1-60 characters; 4rem; לפחות 5; 30 תווים; up to 3 items; 1 to 6 fixes')]
        self.assertEqual(found, ['at most 12 edits', '1-60', '4rem', 'לפחות 5', '30 תווים', 'up to 3 items', '1 to 6'])


for _pair in REG.PAIRS:       # one test per pair, named after it: a failure says which prompt and gate disagree
    setattr(EveryPairAgrees, f'test_pair_{_pair.key}', lambda self, pair=_pair: self.agree(pair))


class EveryPromptOwnerIsPairedOrExcused(unittest.TestCase):
    """The coverage scan: a new module that gives a model a SYSTEM prompt must be registered or excused (with a reason)."""

    def test_no_module_with_a_prompt_is_missing_from_the_registry(self):
        registered = {m for p in REG.PAIRS for m in p.modules}
        missing = sorted(prompt_owners() - registered - set(REG.EXEMPT))
        self.assertEqual(missing, [], 'these modules give a model a SYSTEM prompt and are in no pair of tests/prompt_gate_pairs.py: '
                                      'register a pair (the prompt and the real gate that judges its answer) or add the module to '
                                      'EXEMPT with the reason there is no gate')

    def test_a_registered_or_excused_module_still_owns_a_prompt_and_is_in_one_list_only(self):
        registered = {m for p in REG.PAIRS for m in p.modules}
        owners = prompt_owners()
        self.assertEqual(sorted(registered - owners), [], 'registered, but owns no prompt any more')
        self.assertEqual(sorted(set(REG.EXEMPT) - owners), [], 'excused, but owns no prompt any more: remove the excuse')
        self.assertEqual(sorted(registered & set(REG.EXEMPT)), [], 'registered and excused at once')

    def test_every_excuse_has_a_reason(self):
        for module, reason in REG.EXEMPT.items():
            with self.subTest(module=module):
                self.assertGreaterEqual(len(reason.strip()), 30)

    def test_the_scan_sees_a_prompt_constant_and_an_inline_system_text(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'omni_prod').mkdir()
            (root / 'omni_prod' / 'a.py').write_text('SYSTEM = "x"\n')
            (root / 'omni_prod' / 'b.py').write_text('def f(g):\n    g.complete(system="x" + "y", user="u")\n')
            (root / 'omni_prod' / 'c.py').write_text('def f(g, system):\n    g.complete(system=system, user="u")\n')
            self.assertEqual(prompt_owners(root), {'omni_prod.a', 'omni_prod.b'})


if __name__ == '__main__':
    unittest.main()
