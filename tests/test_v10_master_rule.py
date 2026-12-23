"""V10 step 4 (docs/design/agents-skills-single-source.md): MASTER status words follow a rule on Agent OS.

Each MASTER agent and skill is aliased to the Agent OS agents or skills that are it. Its word may not be above the
design's rule on their statuses (inflation fails, here and in `python -m omni_prod.agent_os.audit`); a word below it
is a held raise, listed, never applied without run evidence. The build path is untouched: product_architect reads the
MASTER keys, allowed skills and the fixed `version`, never a status word.
"""
from __future__ import annotations

import unittest

from omni_prod.agent_os import audit as AU
from omni_prod.agent_os import agents as A
from omni_prod.agent_os import skills as S

RESULT = AU.audit()
FINDINGS = AU.master_findings(RESULT)


def _masters():
    from omni_prod.agents_registry import build_canonical_agents_registry
    from omni_prod.capability_registry import CapabilityRegistry
    from omni_prod.skills_registry import build_canonical_skills_registry
    skills = build_canonical_skills_registry(CapabilityRegistry())
    return skills, build_canonical_agents_registry(skills)


class MasterRule(unittest.TestCase):
    def test_no_master_word_is_above_the_rule(self):
        self.assertEqual(FINDINGS['inflated'], [])
        self.assertEqual(FINDINGS['problems'], [])

    def test_the_rule_is_the_designs(self):
        self.assertEqual(AU.master_word(['IMPLEMENTED']), 'PARTIAL')
        self.assertEqual(AU.master_word(['UNIT_TESTED']), 'PARTIAL')
        self.assertEqual(AU.master_word(['INTEGRATION_TESTED']), 'PARTIAL')
        self.assertEqual(AU.master_word(['REAL_SERVER_VERIFIED']), 'PARTIAL')   # MASTER LIVE: production only
        self.assertEqual(AU.master_word(['LIVE']), 'LIVE')
        self.assertEqual(AU.master_word(['BLOCKED']), 'BLOCKED')
        self.assertEqual(AU.master_word(['NOT_IMPLEMENTED']), 'NOT_IMPLEMENTED')
        self.assertEqual(AU.master_word(['REAL_SERVER_VERIFIED', 'NOT_IMPLEMENTED']), 'NOT_IMPLEMENTED')  # the weakest

    def test_every_master_entry_is_covered(self):
        skills, agents = _masters()
        for a in agents.all():
            self.assertTrue(a.key in A.MASTER_AGENT_ALIASES or a.key in A.MASTER_AGENT_NO_ALIAS, a.key)
        for s in skills.all():
            if s.status.value != 'NOT_IMPLEMENTED':
                self.assertTrue(s.key in S.MASTER_SKILL_ALIASES or s.key in S.MASTER_SKILL_NO_ALIAS, s.key)

    def test_a_word_above_the_rule_is_inflation(self):
        masters = {'agents': {'agent.qa': 'LIVE'}, 'skills': {}}
        found = AU.master_findings(RESULT, masters)
        self.assertEqual(found['inflated'], ['agent.qa: LIVE above the rule (PARTIAL from qa_agent)'])

    def test_a_partial_word_with_no_alias_needs_a_reason(self):
        masters = {'agents': {}, 'skills': {'skill.ecosystem.like': 'PARTIAL'}}
        self.assertIn('skill.ecosystem.like: PARTIAL with no alias and no reason',
                      AU.master_findings(RESULT, masters)['problems'])

    def test_a_held_raise_is_below_the_rule(self):
        # recomputed here, not read from the text the function writes (the review of 851115e4)
        skills, agents = _masters()
        words = {**{a.key: a.status.value for a in agents.all()}, **{k.key: k.status.value for k in skills.all()}}
        agent = {r['agent_key']: r['status'] for r in RESULT['agents']}
        skill = {r['skill_key']: r['status'] for r in RESULT['skills']}
        aliases = {**{k: [agent[a] for a in v[0]] for k, v in A.MASTER_AGENT_ALIASES.items()},
                   **{k: [skill[a] for a in v] for k, v in S.MASTER_SKILL_ALIASES.items()}}
        below = sorted(k for k, st in aliases.items() if AU.MASTER_RANK[words[k]] < AU.MASTER_RANK[AU.master_word(st)])
        self.assertEqual(sorted(line.split(':')[0] for line in FINDINGS['held']), below)
        self.assertTrue(below)

    def test_the_build_path_reads_the_same_versions(self):
        skills, agents = _masters()
        self.assertEqual((skills.version, agents.version), ('m4.95-v2', 'm4.95-v2'))

    def test_the_auditor_fails_on_master_inflation(self):
        self.assertEqual(AU.main([]), 0)

    def test_the_auditor_exits_1_on_an_inflated_master_word(self):
        from unittest import mock
        fake = {'inflated': ['agent.qa: LIVE above the rule (PARTIAL from qa_agent)'], 'held': [], 'problems': []}
        with mock.patch.object(AU, 'master_findings', return_value=fake):
            self.assertEqual(AU.main([]), 1)


if __name__ == '__main__':
    unittest.main()
