"""Record main's digests for the V2 identity harness (review of #756, finding 3).

    python3 scripts/intake_lead_identity.py --root <a checkout of main> --out docs/evidence/v2_wip0/identity_main_<sha8>.json
    python3 scripts/intake_lead_identity.py --root <a checkout> --against docs/evidence/v2_wip0/identity_main_<sha8>.json

The first records, the second compares (exit 1 on any difference). The file is the ONE-TIME proof of a merge, not a
permanent test (CLAUDE.md section 4; review of #756, S1): it names the main it was recorded on and nothing reads it
in CI. The permanent tests compare a checkout with its own runs.

Runs tests/intake_lead_cases.main_digests() of THIS checkout (the harness, the rehearsal driver and the meter's lead
module) against the product code (omni_prod) of --root, with OMNI_INTAKE_LEAD unset. The harness's own modules are
loaded by path; every other module, the supervisor included, is --root's, and the script refuses to write when the
supervisor it ran is not --root's. Deterministic interpreter or the same reading as a scripted model; no network, $0.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument('--root', required=True)
    ap.add_argument('--out')
    ap.add_argument('--against', help='a recorded file: compare this root with it instead of recording')
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    os.environ.pop('OMNI_INTAKE_LEAD', None)
    logging.disable(logging.CRITICAL)
    sys.path.insert(0, str(root))
    import omni_prod.intake  # noqa: F401  (root's package)
    if not (root / 'omni_prod/intake/lead.py').exists():
        _load('omni_prod.intake.lead', HERE / 'omni_prod/intake/lead.py')
    _load('omni_prod.conversation_rehearsal', HERE / 'omni_prod/conversation_rehearsal.py')
    sys.path.insert(0, str(HERE / 'tests'))
    import intake_lead_cases as H
    import omni_prod.conversation.supervisor as S
    if not Path(S.__file__).resolve().is_relative_to(root):
        raise SystemExit(f'the supervisor that ran is {S.__file__}, not under {root}')
    sha = subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=root, capture_output=True, text=True, check=True).stdout.strip()
    digests = H.main_digests(flag=None)
    if args.against:
        want = json.loads(Path(args.against).read_text(encoding='utf-8'))
        diff = sorted(k for k in set(want['digests']) | set(digests) if want['digests'].get(k) != digests.get(k))
        print(f"::notice title=intake lead identity::{len(digests)} cases; {len(diff)} differ from {want['main'][:8]}: {diff}")
        return 1 if diff else 0
    if not args.out:
        raise SystemExit('--out or --against is required')
    Path(args.out).write_text(json.dumps({
        '_about': ('V2 identity harness digests of main (review of #756, finding 3): tests/intake_lead_cases.main_digests() '
                   f'run on the product code of {sha} with OMNI_INTAKE_LEAD unset, by scripts/intake_lead_identity.py. '
                   'Each digest covers every Turn, every stored message without its clock, every brief revision with its '
                   'fingerprint, and the gate-2 plan and price where the conversation reaches it.'),
        'main': sha, 'digests': digests}, ensure_ascii=False, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print(f'::notice title=intake lead identity::{len(digests)} digests of {sha} -> {args.out}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
