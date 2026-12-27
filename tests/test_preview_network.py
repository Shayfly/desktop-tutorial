"""E07 stage 1: the decisions of omni_prod/preview_network.py and its place in the real DockerPreviewProvider.start.
The proof on real containers is scripts/preview_network_live.py (preview-network.yml)."""
from __future__ import annotations

import ipaddress
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
from unittest import mock

from omni_prod import preview_network as net
from omni_prod.preview_durability import fixture_repository
from omni_prod.preview_runtime import DockerPreviewProvider

GOOD = {'Driver': 'bridge', 'EnableIPv6': False, 'Options': {
    'com.docker.network.bridge.enable_icc': 'false', 'com.docker.network.bridge.name': 'omni-prv0'}}


class Docker:
    """Answers by command, and records. `network`: what inspect shows (None: missing until created)."""

    def __init__(self, network=GOOD, guard=0, create=0):
        self.network, self.guard, self.create, self.calls = network, guard, create, []

    def __call__(self, argv, **kw):
        self.calls.append(argv)
        rc, out, err = 0, '', ''
        if argv[1:3] == ['network', 'inspect']:
            rc, out = (1, '[]') if self.network is None else (0, json.dumps([self.network]))
        elif argv[1:3] == ['network', 'create']:
            rc, err = self.create, 'no address pool' if self.create else ''
            self.network = self.network if rc else GOOD
        elif 'apply' in argv:
            rc, err = self.guard, 'not permitted' if self.guard else ''
        elif argv[1] == 'run':
            out = 'cid1'
        elif argv[1] == 'port':
            out = '127.0.0.1:40001'
        return subprocess.CompletedProcess(argv, rc, out, err)

    def preview_runs(self):
        return [c for c in self.calls if c[1] == 'run' and 'apply' not in c]


def start(docker, value):
    provider = DockerPreviewProvider(workspace=None, runner=docker, data_root='')
    with mock.patch.dict(os.environ, {net.FLAG: value}):
        s = provider.start(preview_id='prv_1', project_id='p', version_id='v', repository=fixture_repository('v'))
    provider.remove_workdir(s.workdir)
    return docker


class Flag(unittest.TestCase):
    def test_off_by_default_and_an_unknown_value_raises(self):
        with mock.patch.dict(os.environ):
            os.environ.pop(net.FLAG, None)
            self.assertFalse(net.enabled())
            for value, expected in (('off', False), ('on', True), (' ON ', True)):
                os.environ[net.FLAG] = value
                self.assertIs(net.enabled(), expected)
            for value in ('1', 'true', 'maybe'):
                os.environ[net.FLAG] = value
                with self.assertRaises(ValueError):
                    net.enabled()

    def test_an_unknown_value_starts_no_container(self):
        docker = Docker()
        with self.assertRaises(ValueError):
            start(docker, 'yes')
        self.assertEqual(docker.calls, [])


class Start(unittest.TestCase):
    def test_off_runs_the_same_commands_as_before(self):
        docker = start(Docker(), 'off')
        self.assertEqual([c[1] for c in docker.calls], ['run', 'port'])
        for option in ('--network', '--memory-swap=512m', '--log-opt'):
            self.assertNotIn(option, docker.calls[0])

    def test_on_the_guard_runs_before_the_preview_and_the_preview_joins_the_network(self):
        docker = start(Docker(), 'on')
        self.assertEqual([c[1] for c in docker.calls], ['network', 'run', 'run', 'port'])
        self.assertEqual(docker.calls[1], net.guard_argv())
        (run,) = docker.preview_runs()
        self.assertEqual(run[run.index('--network') + 1], 'omni-preview-net')
        self.assertIn('--memory-swap=512m', run)
        self.assertLess(run.index('--network'), run.index('python:3.11-slim'))

    def test_the_container_name_is_one_per_preview_and_does_not_tell_its_id(self):
        names = {i: net.neutral_name(f'omni-preview-{i}') for i in ('prv_0a1b', 'prv_0a1c', 'prv_0a1b-qa')}
        self.assertEqual(len(set(names.values())), 3)
        self.assertTrue(names['prv_0a1b-qa'].endswith('-qa'))      # sweep_scratch finds the acceptance copy by it
        self.assertFalse(names['prv_0a1b'].endswith('-qa'))
        for name in names.values():
            self.assertRegex(name, r'^omni-preview-[0-9a-f]{24}(-qa)?$')
        (run,) = start(Docker(), 'on').preview_runs()
        self.assertEqual(run[run.index('--name') + 1], net.neutral_name('omni-preview-prv_1'))
        self.assertIn('omni.preview_id=prv_1', run)

    def test_a_missing_network_is_created_without_container_to_container_traffic(self):
        docker = start(Docker(network=None), 'on')
        (create,) = [c for c in docker.calls if c[1:3] == ['network', 'create']]
        self.assertIn('com.docker.network.bridge.enable_icc=false', create)
        self.assertIn('--ipv6=false', create)

    def test_no_preview_starts_when_the_isolation_is_not_in_place(self):
        open_traffic = {**GOOD, 'Options': {**GOOD['Options'], 'com.docker.network.bridge.enable_icc': 'true'}}
        renamed = {**GOOD, 'Options': {**GOOD['Options'], 'com.docker.network.bridge.name': 'br-1'}}
        for name, docker in (('guard', Docker(guard=1)), ('create', Docker(network=None, create=1)),
                             ('icc', Docker(network=open_traffic)), ('bridge', Docker(network=renamed)),
                             ('ipv6', Docker(network={**GOOD, 'EnableIPv6': True}))):
            with self.subTest(name):
                with self.assertRaises(net.IsolationUnavailable):
                    start(docker, 'on')
                self.assertEqual(docker.preview_runs(), [])

    def test_the_guard_holds_only_network_capabilities_and_never_pulls(self):
        argv = net.guard_argv()
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == '--cap-add'], ['NET_ADMIN'])
        self.assertEqual(argv[argv.index('--cap-drop') + 1], 'ALL')
        self.assertEqual(argv[argv.index('--pull') + 1], 'never')
        for forbidden in ('--privileged', '-v', '--mount', '--pid'):
            self.assertNotIn(forbidden, argv)


class Firewall(unittest.TestCase):
    def apply(self, run, switch='1\n'):
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / 'bridge-nf-call-iptables'
            if switch is not None:
                path.write_text(switch)
            net.apply_firewall(run, bridge_switch=path)

    def test_a_kernel_that_does_not_filter_between_containers_is_refused(self):
        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 0, '', '')
        self.apply(run)
        for switch in ('0\n', '', None):
            with self.assertRaisesRegex(net.IsolationUnavailable, 'does not meet the firewall'):
                self.apply(run, switch)

    def test_every_non_public_target_is_refused_and_a_public_one_is_not(self):
        blocked = [ipaddress.ip_network(c) for c in net.BLOCKED_RANGES]
        for ip in ('10.0.0.5', '172.17.0.1', '172.31.255.1', '192.168.1.1', '169.254.169.254', '100.100.0.1',
                   '127.0.0.1', '224.0.0.1', '255.255.255.255', '0.0.0.0', '192.0.0.8', '198.19.0.1'):
            self.assertTrue(any(ipaddress.ip_address(ip) in n for n in blocked), ip)
        for ip in ('8.8.8.8', '1.1.1.1', '172.32.0.1', '100.128.0.1', '192.0.1.1'):
            self.assertFalse(any(ipaddress.ip_address(ip) in n for n in blocked), ip)

    def test_answers_and_dns_come_before_the_refusals(self):
        lines = net.firewall_transaction('', '').splitlines()
        forward = [x for x in lines if x.startswith('-A OMNI-PRV-FWD')]
        self.assertIn('RELATED,ESTABLISHED -j RETURN', forward[0])
        self.assertEqual([x for x in forward if x.endswith('RETURN')][1:], [
            f'-A OMNI-PRV-FWD -d 169.254.169.254/32 -p {p} --dport 53 -j RETURN' for p in ('udp', 'tcp')])
        self.assertEqual(len([x for x in forward[3:] if 'REJECT' in x]), len(net.BLOCKED_RANGES))
        host = [x for x in lines if x.startswith('-A OMNI-PRV-IN')]
        self.assertEqual([('RETURN' in x, 'REJECT' in x) for x in host], [(True, False), (False, True)])
        for x in lines:
            if 'REJECT' in x:
                self.assertNotIn(' -p ', x)     # every protocol, not TCP alone

    def test_our_jumps_are_moved_to_the_top_and_other_rules_are_left_alone(self):
        listing = '\n'.join(['-P FORWARD DROP', '-A FORWARD -s 1.2.3.4/32 -j DROP', net.FORWARD_JUMP, net.FORWARD_JUMP])
        lines = net.firewall_transaction(listing, '-P INPUT ACCEPT').splitlines()
        self.assertEqual(lines[-5:], ['-D FORWARD -i omni-prv0 -j OMNI-PRV-FWD'] * 2 + [
            '-I FORWARD 1 -i omni-prv0 -j OMNI-PRV-FWD', '-I INPUT 1 -i omni-prv0 -j OMNI-PRV-IN', 'COMMIT'])
        self.assertFalse([x for x in lines if '1.2.3.4' in x])

    def test_refused_rules_are_retried_a_bounded_number_of_times_and_then_raise(self):
        def host(refusals):
            calls = []

            def run(argv, **kw):
                calls.append(argv[0])
                bad = argv[0] == 'iptables-restore' and calls.count('iptables-restore') <= refusals
                return subprocess.CompletedProcess(argv, int(bad), '', 'line 3 failed' if bad else '')
            return calls, run
        calls, run = host(2)
        self.apply(run)
        self.assertEqual(calls.count('iptables-restore'), 3)
        calls, run = host(99)
        with self.assertRaisesRegex(net.IsolationUnavailable, 'line 3 failed'):
            self.apply(run)
        self.assertEqual(calls.count('iptables-restore'), 3)

    def test_a_host_whose_chains_are_not_visible_raises(self):
        def run(argv, **kw):
            return subprocess.CompletedProcess(argv, 1, '', 'No chain/target/match by that name')
        with self.assertRaisesRegex(net.IsolationUnavailable, 'not visible'):
            self.apply(run)


class Selftest(unittest.TestCase):
    SEEN = {'router_path': 'attacker:0', 'other_preview_tcp': False, 'host_udp': False, 'metadata': False}

    def result(self, **seen):
        with mock.patch.dict(os.environ, {net.FLAG: 'on'}), \
                mock.patch.object(net, 'attack', return_value={**self.SEEN, **seen}):
            return net.selftest(None)['status']

    def test_one_open_path_or_a_dead_router_path_is_a_failure(self):
        self.assertEqual(self.result(), 'PASS')
        for seen in ({'other_preview_tcp': True}, {'host_udp': True}, {'metadata': True}, {'router_path': ''}):
            self.assertEqual(self.result(**seen), 'FAIL', seen)

    def test_a_probe_that_did_not_run_is_an_error_not_blocked(self):
        broken = subprocess.CompletedProcess([], 1, '', 'no such container')
        with mock.patch.object(net.subprocess, 'run', return_value=broken), self.assertRaises(RuntimeError):
            net.probe('cid', 'tcp', '10.0.0.1', 80)

    def test_an_unknown_flag_value_is_a_red_result_and_not_a_traceback(self):
        with mock.patch.dict(os.environ, {net.FLAG: 'true'}):
            self.assertEqual(net.selftest(None)['status'], 'ERROR')
            self.assertEqual(net.main(['selftest']), 1)


if __name__ == '__main__':
    unittest.main()
