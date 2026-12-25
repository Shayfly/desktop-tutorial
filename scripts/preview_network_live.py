"""Live proof of preview isolation (E07 stage 1): real containers, the production argv, the real guard container and the
kernel's own firewall. .github/workflows/preview-network.yml runs it; it is a script and not a file pytest collects, so
the suite never carries it as a skipped test. Needs root, Docker, iproute2 and the image OMNI_PREVIEW_GUARD_IMAGE
(default omni-preview-worker:latest). It adds a network namespace and touches this machine's firewall:

    sudo -E env "PATH=$PATH" python scripts/preview_network_live.py

Every blocked target is first REACHED by a preview without the isolation, so "blocked" cannot mean "nothing was there".
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from omni_prod import preview_network  # noqa: E402
from omni_prod.preview_durability import fixture_repository  # noqa: E402
from omni_prod.preview_runtime import DockerPreviewProvider  # noqa: E402

NETNS = 'omni-prv-test'
METADATA, PRIVATE, PUBLIC = '169.254.169.254', '10.77.0.10', '203.0.113.10'  # 203.0.113.0/24: documentation range
LISTEN = '''
import socket, sys, threading, time
u = socket.socket(type=socket.SOCK_DGRAM); u.bind((sys.argv[1].split(":")[0], 5353))
def echo():
    while True:
        data, sender = u.recvfrom(64); u.sendto(data, sender)
threading.Thread(target=echo, daemon=True).start()
keep = [socket.create_server((ip, int(port))) for ip, port in (a.split(":") for a in sys.argv[1:])]
print("ready", flush=True)
time.sleep(600)
'''


def sh(*argv, check=True):
    return subprocess.run(argv, check=check, capture_output=True, text=True)


def switch(value):
    return mock.patch.dict(os.environ, {preview_network.FLAG: value})


class LivePreviewNetwork(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if os.geteuid() != 0 or not shutil.which('docker'):
            raise RuntimeError('needs root and docker')
        cls.addClassCleanup(sh, 'ip', 'netns', 'del', NETNS, check=False)
        sh('ip', 'netns', 'add', NETNS)
        sh('ip', 'link', 'add', 'omnitest0', 'type', 'veth', 'peer', 'name', 'eth0', 'netns', NETNS)
        sh('ip', 'addr', 'add', '198.51.100.1/30', 'dev', 'omnitest0')
        sh('ip', 'link', 'set', 'omnitest0', 'up')
        inside = ('ip', '-n', NETNS)
        sh(*inside, 'link', 'set', 'lo', 'up')
        sh(*inside, 'link', 'set', 'eth0', 'up')
        sh(*inside, 'addr', 'add', '198.51.100.2/30', 'dev', 'eth0')
        sh(*inside, 'route', 'add', 'default', 'via', '198.51.100.1')
        for ip in (METADATA, PRIVATE, PUBLIC):
            sh(*inside, 'addr', 'add', f'{ip}/32', 'dev', 'lo')
            sh('ip', 'route', 'replace', f'{ip}/32', 'via', '198.51.100.2')
        listener = subprocess.Popen(
            ['ip', 'netns', 'exec', NETNS, 'python3', '-c', LISTEN, f'{PRIVATE}:5432', f'{METADATA}:80',
             f'{METADATA}:53', f'{PUBLIC}:443'], stdout=subprocess.PIPE, text=True)
        cls.addClassCleanup(lambda: (listener.kill(), listener.wait(), listener.stdout.close()))
        assert listener.stdout.readline().strip() == 'ready'

    def setUp(self):
        self.provider = DockerPreviewProvider(workspace=None, data_root='')

    def preview(self, tag):
        s = self.provider.start(preview_id=f'prv_net{time.time_ns()}{tag}', project_id=tag, version_id='v',
                                repository=fixture_repository(tag))
        self.addCleanup(self.provider.remove_workdir, s.workdir)
        self.addCleanup(self.provider.stop, s.container_id)
        return s.container_id

    def reach(self, cid):
        return {name: preview_network.probe(cid, *target)[0] for name, target in {
            'metadata': ('tcp', METADATA, 80), 'dns': ('tcp', METADATA, 53), 'private': ('tcp', PRIVATE, 5432),
            'private_udp': ('udp', PRIVATE, 5353), 'private_icmp': ('icmp', PRIVATE), 'public': ('tcp', PUBLIC, 443)}.items()}

    def test_off_every_target_is_reachable_so_the_probe_can_tell(self):
        with switch('off'):
            seen = preview_network.attack(self.provider)
            self.assertEqual({k for k, v in seen.items() if v is not True}, {'router_path', 'other_preview_id'})
            self.assertEqual(set(self.reach(self.preview('off')).values()), {True})

    def test_on_only_the_router_path_dns_and_the_public_internet_stay_open(self):
        with switch('on'):
            result = preview_network.selftest(self.provider)
            self.assertEqual(result['status'], 'PASS', result)
            self.assertEqual(self.reach(self.preview('on')), {
                'metadata': False, 'dns': True, 'private': False, 'private_udp': False, 'private_icmp': False,
                'public': True})

    def test_on_a_container_of_another_docker_network_is_out_of_reach(self):
        with switch('off'):
            other = self.preview('other')
        ip, _ = preview_network.addresses(other)
        time.sleep(2)
        with switch('on'):
            self.assertFalse(preview_network.probe(self.preview('on'), 'tcp', ip, 8000)[0])
        with switch('off'):
            self.assertTrue(preview_network.probe(self.preview('off'), 'tcp', ip, 8000)[0])

    def test_on_the_box_has_no_swap_a_bounded_log_and_one_network(self):
        with switch('on'):
            info = json.loads(sh('docker', 'inspect', self.preview('on')).stdout)[0]
        host = info['HostConfig']
        self.assertEqual((host['Memory'], host['MemorySwap']), (512 * 2**20, 512 * 2**20))
        self.assertEqual(host['LogConfig'], {'Type': 'json-file', 'Config': {'max-size': '10m', 'max-file': '2'}})
        self.assertEqual(list(info['NetworkSettings']['Networks']), [preview_network.NETWORK])

    def test_docker_names_do_tell_previews_apart_so_the_id_must_not_be_in_them(self):
        with switch('on'):
            victim, attacker = self.preview('victim'), self.preview('attacker')
        answered, name = preview_network.probe(attacker, 'name', preview_network.addresses(victim)[0])
        self.assertTrue(answered and name.startswith('omni-preview-'), name)  # Docker does answer; what it says is neutral
        self.assertNotIn('prv_', name)

    def test_the_isolation_does_not_need_dockers_own_chains(self):
        saved = sh('iptables', '-S', 'FORWARD').stdout.splitlines()
        jumps = [r.split()[1:] for r in saved if r.startswith('-A') and 'DOCKER' in r]
        self.assertTrue(jumps)
        self.addCleanup(lambda: [sh('iptables', '-A', *j) for j in jumps] + [sh('iptables', *saved[0].split())])
        sh('iptables', '-P', 'FORWARD', 'ACCEPT')
        sh('iptables', '-F', 'FORWARD')
        with switch('on'):
            victim, attacker = self.preview('victim'), self.preview('attacker')
        time.sleep(2)
        self.assertFalse(preview_network.probe(attacker, 'tcp', preview_network.addresses(victim)[0], 8000)[0])

    def test_a_kernel_that_skips_the_firewall_between_containers_starts_nothing(self):
        with switch('on'):
            self.preview('first')                              # Docker loads the switch with the first isolated network
        self.addCleanup(preview_network.BRIDGE_SWITCH.write_text, '1')
        preview_network.BRIDGE_SWITCH.write_text('0')
        with switch('on'), self.assertRaisesRegex(preview_network.IsolationUnavailable, 'does not meet the firewall'):
            self.preview('never')

    def test_the_next_start_puts_back_rules_that_a_firewall_reload_removed(self):
        with switch('on'):
            self.preview('first')
            for jump in (preview_network.FORWARD_JUMP, preview_network.INPUT_JUMP):
                sh('iptables', '-D', *jump.split()[1:])
            sh('iptables', '-I', 'INPUT', '1', '-p', 'tcp', '--dport', '443', '-j', 'ACCEPT')
            self.addCleanup(sh, 'iptables', '-D', 'INPUT', '-p', 'tcp', '--dport', '443', '-j', 'ACCEPT')
            cid = self.preview('second')
        self.assertFalse(preview_network.probe(cid, 'tcp', PRIVATE, 5432)[0])
        for chain, jump in (('FORWARD', preview_network.FORWARD_JUMP), ('INPUT', preview_network.INPUT_JUMP)):
            rules = [r for r in sh('iptables', '-S', chain).stdout.splitlines() if r.startswith('-A')]
            self.assertEqual((rules[0], rules.count(jump)), (jump, 1))

    def test_without_the_guard_nothing_starts(self):
        before = sh('docker', 'ps', '-aq').stdout
        with switch('on'), mock.patch.dict(os.environ, {'OMNI_PREVIEW_GUARD_IMAGE': 'omni-no-such-image:none'}):
            with self.assertRaisesRegex(preview_network.IsolationUnavailable, 'firewall was not applied'):
                self.preview('never')
        self.assertEqual(sh('docker', 'ps', '-aq').stdout, before)


if __name__ == '__main__':
    unittest.main()
