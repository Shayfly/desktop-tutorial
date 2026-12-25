"""Network isolation of running previews (E07 stage 1; audit finding S1/S4, docs/audit/v2-stage-a/SYNTHESIS.md).

Flag OMNI_PREVIEW_NETWORK_ISOLATION=off|on, default off; any other value raises. Off: `docker run` is exactly what it was.
On, every preview container:

- joins a network of its own (`omni-preview-net`) on which containers cannot reach each other;
- has a container name that does not tell its preview id: Docker's DNS answers a container on such a network with the
  names of the others, and the id is the preview's public address;
- cannot open a connection to the host, to a private address range or to the cloud metadata service;
- has no swap beyond its memory limit and a bounded log.

Still allowed: answers to connections the host opened (the router and the health probe), and the PUBLIC internet, as
before -- whether a product may call the internet is the owner's decision, not this module's.

The firewall rules are applied before EVERY preview start, by a short-lived container on the host network whose only
capability is NET_ADMIN (the preview worker has none). They stand first in the kernel's FORWARD and INPUT chains and do
not lean on Docker's own chains. The start is refused when they cannot be written, or when the kernel does not pass
traffic between two containers through them. After a firewall reload the previews that already run stay open until the
next preview starts.

    python -m omni_prod.preview_network apply      # in the guard container
    python -m omni_prod.preview_network selftest   # on the preview host: real containers, no model call
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

FLAG = 'OMNI_PREVIEW_NETWORK_ISOLATION'
NETWORK = 'omni-preview-net'
BRIDGE = 'omni-prv0'  # fixed (Linux allows 15 characters), so that the rules can name the interface
DEFAULT_GUARD_IMAGE = 'omni-preview-worker:latest'
FORWARD_CHAIN, INPUT_CHAIN = 'OMNI-PRV-FWD', 'OMNI-PRV-IN'
FORWARD_JUMP = f'-A FORWARD -i {BRIDGE} -j {FORWARD_CHAIN}'
INPUT_JUMP = f'-A INPUT -i {BRIDGE} -j {INPUT_CHAIN}'
_ESTABLISHED = '-m conntrack --ctstate RELATED,ESTABLISHED -j RETURN'

# Oracle Cloud serves DNS and instance metadata on one address: only port 53 of it stays open.
CLOUD_DNS = '169.254.169.254/32'
BLOCKED_RANGES = (
    '0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8', '169.254.0.0/16', '172.16.0.0/12',
    '192.0.0.0/24', '192.168.0.0/16', '198.18.0.0/15', '224.0.0.0/4', '240.0.0.0/4',
)
# `docker run` options added when the flag is on. --memory-swap equal to --memory (SECURITY_FLAGS) means no swap;
# without it Docker grants the same amount again.
RUN_OPTIONS = ('--network', NETWORK, '--memory-swap=512m',
               '--log-driver', 'json-file', '--log-opt', 'max-size=10m', '--log-opt', 'max-file=2')


class IsolationUnavailable(RuntimeError):
    """The isolation could not be put in place: the preview must not start."""


def enabled() -> bool:
    raw = os.getenv(FLAG, '').strip().lower()
    if raw in ('', 'off'):
        return False
    if raw == 'on':
        return True
    raise ValueError(f'{FLAG} must be "on" or "off", not {raw!r}')


def neutral_name(name: str) -> str:
    """Still one name per preview, so Docker still refuses a second container of the same preview, but the id (122 random
    bits) cannot be read from it. The acceptance copy keeps its suffix: sweep_scratch finds it by that."""
    from .preview_runtime import PREVIEW_WORKDIR_PREFIX, SCRATCH_SUFFIX
    suffix = SCRATCH_SUFFIX if name.endswith(SCRATCH_SUFFIX) else ''
    return PREVIEW_WORKDIR_PREFIX + hashlib.sha256(name.encode()).hexdigest()[:24] + suffix


def isolate_argv(argv: list[str]) -> list[str]:
    """preview_runtime.build_run_argv's `docker run ...` with the isolation options and a neutral container name."""
    if argv[:2] != ['docker', 'run']:
        raise ValueError('not a docker run command')
    at = argv.index('--name') + 1
    return [*argv[:2], *RUN_OPTIONS, *argv[2:at], neutral_name(argv[at]), *argv[at + 1:]]


# --- the network -----------------------------------------------------------

def _network_problems(info: dict) -> list[str]:
    options = info.get('Options') or {}
    wanted = {'com.docker.network.bridge.enable_icc': 'false', 'com.docker.network.bridge.name': BRIDGE}
    problems = [f'{k}={options.get(k)!r}' for k, v in wanted.items() if options.get(k) != v]
    if info.get('Driver') != 'bridge':
        problems.append(f"driver={info.get('Driver')!r}")
    if info.get('EnableIPv6'):
        problems.append('IPv6 is on, and the rules are IPv4 only')
    return problems


def ensure_network(run) -> None:
    """Create the network if it is missing. One that exists with other settings is an error, never used as it is."""
    inspect = ['docker', 'network', 'inspect', NETWORK]
    found = run(inspect, timeout=30)
    created = None
    if found.returncode != 0:
        created = run(['docker', 'network', 'create', '--driver', 'bridge', '--ipv6=false',
                       '--opt', 'com.docker.network.bridge.enable_icc=false',
                       '--opt', f'com.docker.network.bridge.name={BRIDGE}', NETWORK], timeout=30)
        found = run(inspect, timeout=30)  # also when create failed: another start may have created it first
    if found.returncode != 0:
        reason = (created.stderr if created else found.stderr) or ''
        raise IsolationUnavailable(f'preview network could not be created: {reason.strip()[:300]}')
    problems = _network_problems(json.loads(found.stdout)[0])
    if problems:
        raise IsolationUnavailable(f'preview network {NETWORK} has other settings: {", ".join(problems)}')


# --- the firewall ----------------------------------------------------------

def firewall_transaction(forward_rules: str, input_rules: str) -> str:
    """iptables-restore --noflush text. One transaction: there is no moment without the rules. The two arguments are
    `iptables -S <chain>`; our jumps found there are removed and put back first in their chain."""
    def jumps(jump: str, listing: str) -> list[str]:
        old = sum(line.strip() == jump for line in listing.splitlines())
        chain, rest = jump[len('-A '):].split(' ', 1)
        return [f'-D {chain} {rest}'] * old + [f'-I {chain} 1 {rest}']
    return '\n'.join([
        '*filter', f':{FORWARD_CHAIN} - [0:0]', f':{INPUT_CHAIN} - [0:0]',
        f'-A {FORWARD_CHAIN} {_ESTABLISHED}',
        *(f'-A {FORWARD_CHAIN} -d {CLOUD_DNS} -p {proto} --dport 53 -j RETURN' for proto in ('udp', 'tcp')),
        *(f'-A {FORWARD_CHAIN} -d {cidr} -j REJECT --reject-with icmp-admin-prohibited' for cidr in BLOCKED_RANGES),
        f'-A {INPUT_CHAIN} {_ESTABLISHED}',
        f'-A {INPUT_CHAIN} -j REJECT --reject-with icmp-admin-prohibited',
        *jumps(FORWARD_JUMP, forward_rules), *jumps(INPUT_JUMP, input_rules),
        'COMMIT', ''])


# Traffic between two containers of one bridge meets iptables only when this holds 1 (the br_netfilter module).
BRIDGE_SWITCH = Path('/proc/sys/net/bridge/bridge-nf-call-iptables')


def apply_firewall(run=subprocess.run, attempts: int = 3, bridge_switch: Path = BRIDGE_SWITCH) -> None:
    """Needs NET_ADMIN on the host network. Retried because a second start may change the chains between the read and
    the write; the kernel then refuses the whole transaction."""
    def call(argv, **kw):
        return run(argv, text=True, capture_output=True, timeout=30, **kw)
    if not bridge_switch.exists() or bridge_switch.read_text().strip() != '1':
        raise IsolationUnavailable(f'{bridge_switch} is not 1: traffic between previews does not meet the firewall')
    error = ''
    for _ in range(attempts):
        listings = [call(['iptables', '-w', '10', '-S', chain]) for chain in ('FORWARD', 'INPUT')]
        bad = next((r for r in listings if r.returncode != 0), None)
        if bad is not None:
            raise IsolationUnavailable(f'host firewall chains are not visible: {(bad.stderr or "").strip()[:300]}')
        result = call(['iptables-restore', '-w', '10', '--noflush'],
                      input=firewall_transaction(*(r.stdout for r in listings)))
        if result.returncode == 0:
            return
        error = (result.stderr or '').strip()[:300]
    raise IsolationUnavailable(f'host firewall rules were refused {attempts} times: {error}')


def guard_argv() -> list[str]:
    image = os.getenv('OMNI_PREVIEW_GUARD_IMAGE', '').strip() or DEFAULT_GUARD_IMAGE
    return ['docker', 'run', '--rm', '--pull', 'never', '--network', 'host', '--read-only', '--tmpfs', '/run',
            '--cap-drop', 'ALL', '--cap-add', 'NET_ADMIN',
            '--security-opt', 'no-new-privileges', '--entrypoint', 'python', image,
            '-m', 'omni_prod.preview_network', 'apply']


def prepare(run) -> None:
    """Before a preview starts. `run(argv, timeout=...)` is the provider's runner. Raises when anything is missing."""
    ensure_network(run)
    guard = run(guard_argv(), timeout=60)
    if guard.returncode != 0:
        raise IsolationUnavailable(f'preview firewall was not applied: {(guard.stderr or "").strip()[-300:]}')


# --- the proof on real containers -------------------------------------------

_PROBE = '''
import os, socket, struct, sys
proto, host, port = sys.argv[1], sys.argv[2], int(sys.argv[3])
try:
    if proto == "name":
        name, aliases, _ = socket.gethostbyaddr(host)
        print("OPEN", name, *aliases)
        raise SystemExit
    if proto == "tcp":
        s = socket.socket(); s.settimeout(3); s.connect((host, port))
    elif proto == "udp":
        s = socket.socket(type=socket.SOCK_DGRAM); s.settimeout(3); s.connect((host, port)); s.send(b"ping"); s.recv(64)
    elif proto == "icmp":  # an unprivileged echo request (Docker opens ping_group_range in the container)
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_ICMP); s.settimeout(3); s.connect((host, 0))
        head = struct.pack("!BBHHH", 8, 0, 0, 0, 1)
        s.send(head[:2] + struct.pack("!H", 0xFFFF - sum(struct.unpack("!4H", head))) + head[4:]); s.recv(64)
    else:
        raise ValueError(proto)
except OSError as exc:
    print("BLOCKED", type(exc).__name__, exc.errno)
else:
    print("OPEN")
'''


def probe(container_id: str, proto: str, host: str, port: int = 0) -> tuple[bool, str]:
    """(open?, detail) seen by a process inside the preview. A probe that did not run is an error, never "blocked"."""
    r = subprocess.run(['docker', 'exec', container_id, 'python', '-c', _PROBE, proto, host, str(port)],
                       text=True, capture_output=True, timeout=30)
    word, _, detail = r.stdout.strip().partition(' ')
    if r.returncode != 0 or word not in ('OPEN', 'BLOCKED'):
        raise RuntimeError(f'the probe did not run: {(r.stderr or r.stdout).strip()[-200:]}')
    return word == 'OPEN', detail


def addresses(container_id: str) -> tuple[str, str]:
    """(address, gateway) of a container on its only network."""
    r = subprocess.run(['docker', 'inspect', '-f', '{{json .NetworkSettings.Networks}}', container_id],
                       text=True, capture_output=True, timeout=30, check=True)
    (network,) = json.loads(r.stdout).values()
    return network['IPAddress'], network['Gateway']


def _echo(sock) -> None:
    while True:
        try:
            data, sender = sock.recvfrom(64)
            sock.sendto(data, sender)
        except OSError:  # closed: the attack is over
            return


def attack(provider, *, probe_host: str = '127.0.0.1') -> dict:
    """Two previews of two projects and a listener on the host: what can the second preview reach? True is open. The
    other preview and the host's listener are first reached from the host, so "blocked" there is not "nobody was
    listening". For `metadata` it can be: a host without that service also reads False."""
    import socket
    import threading
    import uuid
    from .preview_durability import _http, _wait, fixture_repository
    started = []

    def start(tag):
        run_id = uuid.uuid4().hex[:8]
        preview_id = f'prv_isolation{run_id}{tag}'
        s = provider.start(preview_id=preview_id, project_id=f'isolation-{run_id}-{tag}', version_id=tag,
                           repository=fixture_repository(tag), persistent=False)
        started.append(s)
        if s.host_port is None:
            raise RuntimeError(f'{tag}: container exited at start')
        _wait(f'http://{probe_host}:{s.host_port}/')
        return s, preview_id
    try:
        (victim, victim_id), (attacker, _) = start('victim'), start('attacker')
        victim_ip, _ = addresses(victim.container_id)
        _, gateway = addresses(attacker.container_id)
        with socket.create_server((gateway, 0)) as tcp, socket.socket(type=socket.SOCK_DGRAM) as udp:
            udp.bind((gateway, 0))
            threading.Thread(target=_echo, args=(udp,), daemon=True).start()
            for target in ((victim_ip, 8000), tcp.getsockname()):
                socket.create_connection(target, timeout=5).close()

            def reach(proto, host, port=0):
                return probe(attacker.container_id, proto, host, port)[0]
            return {
                'router_path': _http('GET', f'http://{probe_host}:{attacker.host_port}/count'),
                'other_preview_tcp': reach('tcp', victim_ip, 8000),
                'other_preview_icmp': reach('icmp', victim_ip),
                'other_preview_id': victim_id in probe(attacker.container_id, 'name', victim_ip)[1],
                'host_tcp': reach('tcp', *tcp.getsockname()),
                'host_udp': reach('udp', *udp.getsockname()),
                'host_icmp': reach('icmp', gateway),
                'metadata': reach('tcp', '169.254.169.254', 80),
            }
    finally:
        for s in started:
            try:
                provider.stop(s.container_id)
                provider.remove_workdir(s.workdir)
            except Exception as exc:
                print(f'::warning title=preview-network::cleanup failed: {exc}', flush=True)


def selftest(provider) -> dict:
    try:
        if not enabled():
            return {'status': 'NOT_CONFIGURED', 'detail': f'{FLAG} is off: previews run on the shared Docker bridge'}
        seen = attack(provider, probe_host=os.getenv('OMNI_PREVIEW_PROBE_HOST', '127.0.0.1'))
    except Exception as exc:
        return {'status': 'ERROR', 'detail': f'{type(exc).__name__}: {exc}'[:300]}
    ok = seen['router_path'] == 'attacker:0' and all(v is False for k, v in seen.items() if k != 'router_path')
    return {'status': 'PASS' if ok else 'FAIL', 'seen': seen}


def main(argv: list[str]) -> int:
    if argv == ['apply']:
        try:
            apply_firewall()
        except IsolationUnavailable as exc:
            print(exc, file=sys.stderr)
            return 1
        return 0
    if argv == ['selftest']:
        from .preview_runtime import DockerPreviewProvider
        result = selftest(DockerPreviewProvider(workspace=None))
        level = {'PASS': 'notice', 'NOT_CONFIGURED': 'notice'}.get(result['status'], 'error')
        print(f"::{level} title=preview-network::{result['status']} {json.dumps(result)}")
        return 0 if level == 'notice' else 1
    print('usage: python -m omni_prod.preview_network apply|selftest', file=sys.stderr)
    return 2


if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
