"""V10 step 3 (docs/design/agents-skills-single-source.md): every other skill list points into Agent OS.

- a §9 catalog spec names the Agent OS skill it is (`SkillSpec.skill_key`), or none with a reason;
- a runtime prompt skill or gate unit is cited by an Agent OS skill (`agent_os.skills.LINKS`) only where the link moves
  no status, or is in `UNLINKED` with a reason;
- docs/SKILL_CROSSREF.md is generated, never hand-edited.
Nothing here changes a status, a permission or a prompt.
"""
from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

from omni_prod import skill_catalog as C
from omni_prod.agent_os import audit as AU
from omni_prod.agent_os import skills as S
from omni_prod.registry_audit import load_lock

ROOT = Path(__file__).resolve().parents[1]
RESULT = AU.audit()


class CatalogSkillKey(unittest.TestCase):
    def test_every_spec_mapping_is_right(self):
        self.assertEqual(C.skill_key_findings(), [])

    def test_the_check_refuses_an_unknown_key(self):
        bad = replace(C.BY_KEY['intent.parse'], skill_key='intent_classificationn')
        self.assertIn('intent.parse: unknown skill_key intent_classificationn', C.skill_key_findings(catalog=(bad,)))

    def test_the_check_refuses_a_key_that_shares_no_code(self):
        bad = replace(C.BY_KEY['intent.parse'], skill_key='secret_detection')
        self.assertIn('intent.parse: secret_detection shares no code with it', C.skill_key_findings(catalog=(bad,)))

    def test_the_check_refuses_no_key_and_no_reason(self):
        bad = replace(C.BY_KEY['brief.summarize'], skill_key_reason=' ')
        self.assertIn('brief.summarize: no skill_key and no reason', C.skill_key_findings(catalog=(bad,)))

    def test_the_check_refuses_a_key_and_a_reason(self):
        bad = replace(C.BY_KEY['intent.parse'], skill_key_reason='none fits')
        self.assertIn('intent.parse: a skill_key and a reason for having none', C.skill_key_findings(catalog=(bad,)))


class RuntimeLinks(unittest.TestCase):
    def test_every_runtime_skill_and_unit_is_linked_or_unlinked(self):
        cited = {sym for s in S.SKILLS for sym in s.implementation_location}
        for sym in AU.runtime_skill_symbols():
            self.assertTrue((sym in cited) != (sym in S.UNLINKED), sym)   # exactly one: a new orphan fails here

    def test_every_unlinked_entry_is_a_real_symbol(self):
        self.assertLessEqual(set(S.UNLINKED), set(AU.runtime_skill_symbols()))
        for reason in S.UNLINKED.values():
            self.assertTrue(reason.strip())

    def test_every_link_is_to_a_skill_and_of_a_runtime_symbol(self):
        self.assertLessEqual(set(S.LINKS), set(S.BY_KEY))
        self.assertLessEqual({sym for v in S.LINKS.values() for sym in v}, set(AU.runtime_skill_symbols()))

    def test_no_link_moves_a_status(self):
        lock = load_lock()
        for key, links in S.LINKS.items():
            s = S.BY_KEY[key]
            without = replace(s, implementation_location=tuple(i for i in s.implementation_location if i not in links))
            self.assertEqual(AU.status_of(s, lock)['status'], AU.status_of(without, lock)['status'], key)


class CrossReference(unittest.TestCase):
    def test_the_committed_crossref_is_the_generated_one(self):
        self.assertEqual((ROOT / 'docs' / 'SKILL_CROSSREF.md').read_text(encoding='utf-8'), AU.crossref_markdown(RESULT))


if __name__ == '__main__':
    unittest.main()
