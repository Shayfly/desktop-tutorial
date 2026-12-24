"""V10 step 2 (docs/design/agents-skills-single-source.md): one agent namespace.

A catalog role names the Agent OS agents that do its work (`AgentRole.agent_keys`); a verifier is an `agent_key` and
nothing else (the three catalog names of `_EXTRA_VERIFIERS` are absorbed); and the skills no agent may use are a
reported finding, not a failure. Nothing here changes a status, a permission or anything a build reads.
"""
from __future__ import annotations

import unittest
from dataclasses import replace

from omni_prod import agent_catalog as C
from omni_prod import runtime_bindings as RB
from omni_prod.agent_os import agents as A
from omni_prod.agent_os import audit as AU
from omni_prod.agent_os.skills import SKILLS

RESULT = AU.audit()


class AgentKeys(unittest.TestCase):
    def test_every_role_mapping_is_right(self):
        self.assertEqual(C.agent_key_findings(), [])

    def test_every_bound_role_is_mapped_or_explained(self):
        for role in RB.BY_ROLE:
            r = C.BY_KEY[role]
            self.assertTrue(r.agent_keys or r.agent_keys_reason.strip(), role)
        # the four bound roles with no exact code match (coordinator decision): one mapped, three explained
        self.assertEqual(C.BY_KEY['repository_maintainer'].agent_keys, ('release_agent',))
        for role in ('capability_resolver', 'registry_auditor', 'provider_evaluator'):
            self.assertEqual(C.BY_KEY[role].agent_keys, (), role)
            self.assertIn('declared by no agent', C.BY_KEY[role].agent_keys_reason, role)

    def test_the_check_refuses_an_unknown_key(self):
        bad = replace(C.BY_KEY['frontend_developer'], agent_keys=('frontend_agentt',))
        self.assertIn('frontend_developer: unknown agent_key frontend_agentt', C.agent_key_findings(catalog=(bad,)))

    def test_the_check_refuses_a_bound_role_with_no_agent_and_no_reason(self):
        bad = replace(C.BY_KEY['capability_resolver'], agent_keys_reason='')
        self.assertIn('capability_resolver: bound in runtime_bindings with agent_keys=() and no reason',
                      C.agent_key_findings(catalog=(bad,)))

    def test_the_check_refuses_an_agent_that_shares_no_code(self):
        bad = replace(C.BY_KEY['frontend_developer'], agent_keys=('security_agent',))
        self.assertIn('frontend_developer: agent security_agent shares no code symbol with the binding',
                      C.agent_key_findings(catalog=(bad,)))

    def test_the_check_refuses_agents_and_a_reason_for_none(self):
        bad = replace(C.BY_KEY['frontend_developer'], agent_keys_reason='none fits')
        self.assertIn('frontend_developer: agent_keys and a reason for having none', C.agent_key_findings(catalog=(bad,)))

    def test_the_check_refuses_an_unexplained_agent_that_shares_code(self):
        bad = replace(C.BY_KEY['frontend_developer'], agent_keys=('frontend_agent',))   # coding_agent dropped
        self.assertIn('frontend_developer: agent coding_agent shares a code symbol with the binding but is not mapped '
                      'and has no reason', C.agent_key_findings(catalog=(bad,)))
        self.assertEqual([f for f in C.agent_key_findings() if f.startswith('frontend_developer:')], [])

    def test_a_role_with_no_agents_does_not_hide_a_sharer(self):
        # the review of a84b5b1: the sharer check also runs when agent_keys is empty
        bad = replace(C.BY_KEY['frontend_developer'], agent_keys=(), agent_keys_reason='none fits')
        self.assertIn('frontend_developer: agent frontend_agent shares a code symbol with the binding but is not mapped '
                      'and has no reason', C.agent_key_findings(catalog=(bad,)))

    def test_the_writer_of_the_codegen_task_is_mapped(self):
        # the review of #917 (S1): the recorder writes codegen to coding_agent, which shares GeneratorAgent
        from omni_prod.agent_os.recorder import MODEL_TASK_AGENT
        self.assertEqual(MODEL_TASK_AGENT['codegen'][0], 'coding_agent')
        for role in ('frontend_developer', 'backend_developer'):
            self.assertIn('coding_agent', C.BY_KEY[role].agent_keys, role)

    def test_same_module_another_symbol_is_not_shared_code(self):
        # the review of #917 (N2): a module in common is not a symbol in common
        bad = replace(C.BY_KEY['frontend_developer'], agent_keys=('architecture_agent',))  # ArchitectAgent vs GeneratorAgent
        self.assertIn('frontend_developer: agent architecture_agent shares no code symbol with the binding',
                      C.agent_key_findings(catalog=(bad,)))

    def test_no_agent_was_added(self):
        self.assertEqual(len(A.AGENTS), 54)
        self.assertEqual(len(C.CATALOG), 61)


class OneVerifierNamespace(unittest.TestCase):
    def test_the_hidden_namespace_is_gone(self):
        self.assertFalse(hasattr(A, '_EXTRA_VERIFIERS'))
        for old, new in A.ABSORBED_VERIFIERS.items():
            self.assertNotIn(old, A.BY_KEY, old)
            self.assertIn(new, A.BY_KEY, new)
        names = {a.verifier for a in A.AGENTS} | {s.verifier_agent for s in SKILLS} | {s.primary_agent for s in SKILLS}
        self.assertFalse(names & set(A.ABSORBED_VERIFIERS))

    def test_every_verifier_is_an_agent(self):
        for a in A.AGENTS:
            self.assertTrue(a.verifier == '' or a.verifier in A.BY_KEY, a.agent_key)
            self.assertNotEqual(a.verifier, a.agent_key, a.agent_key)
        for s in SKILLS:
            self.assertIn(s.verifier_agent, A.BY_KEY, s.skill_key)
            self.assertIn(s.primary_agent, A.BY_KEY, s.skill_key)

    def test_the_25_skills_of_the_absorbed_names_resolve(self):
        moved = [s for s in SKILLS if s.category in ('Discovery / Requirements', 'Analytics')]
        self.assertEqual(len(moved), 25)
        for s in moved:
            self.assertIn(s.verifier_agent, ('behavioral_acceptance_agent', 'compliance_ip_agent'), s.skill_key)

    def test_the_auditor_refuses_a_verifier_outside_the_agents(self):
        self.assertEqual(AU.inflation_findings(RESULT), [])
        for old in A.ABSORBED_VERIFIERS:
            agent = dict(RESULT['agents'][0], verifier=old)
            found = AU.inflation_findings({'agents': [agent], 'skills': []})
            self.assertIn(f"{agent['agent_key']}: unknown verifier {old}", found)
            skill = dict(RESULT['skills'][0], verifier_agent=old)
            found = AU.inflation_findings({'agents': RESULT['agents'], 'skills': [skill]})
            self.assertIn(f"{skill['skill_key']}: unknown verifier_agent {old}", found)
            skill = dict(RESULT['skills'][0], primary_agent=old)                 # the review of #917 (N3)
            found = AU.inflation_findings({'agents': RESULT['agents'], 'skills': [skill]})
            self.assertIn(f"{skill['skill_key']}: unknown primary_agent {old}", found)

    def test_the_auditor_refuses_a_skill_verified_by_its_own_primary_agent(self):
        # law 7, the review of #917 (N1)
        skill = dict(RESULT['skills'][0])
        skill['verifier_agent'] = skill['primary_agent']
        found = AU.inflation_findings({'agents': RESULT['agents'], 'skills': [skill]})
        self.assertIn(f"{skill['skill_key']}: verified by its own primary agent {skill['primary_agent']}", found)


class SkillPermissionReport(unittest.TestCase):
    def test_the_report_is_what_the_contracts_say(self):
        rep = AU.skill_permission_report(RESULT)
        allowed = {a.agent_key: set(a.allowed_skills) for a in A.AGENTS}
        anyone = set().union(*allowed.values())
        lacks = {s.skill_key for s in SKILLS if s.skill_key not in allowed[s.primary_agent]}
        self.assertEqual(set(rep['primary_agent_lacks_permission']), lacks)
        self.assertEqual(set(rep['allowed_to_no_agent']), lacks - anyone)
        self.assertEqual(set(rep['allowed_only_to_another_agent']), lacks & anyone)
        self.assertTrue(rep['allowed_to_no_agent'], 'a finding list: empty would mean every skill is allowed')

    def test_the_report_changes_no_permission(self):
        before = {a.agent_key: a.allowed_skills for a in A.AGENTS}
        AU.skill_permission_report(RESULT)
        self.assertEqual({a.agent_key: a.allowed_skills for a in A.AGENTS}, before)
        self.assertEqual(AU.main(['--skill-permissions']), 0)


if __name__ == '__main__':
    unittest.main()
