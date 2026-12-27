"""Deploy check: the worker's OMNI_PLAN_DRIVEN is a value the worker knows (python -m omni_prod.plan_flag_check).

An unknown value (the old '1' included) ends every build by name, other customers' too. It can sit in the worker secret,
which nobody can read, so this runs in the new image with the new environment BEFORE the workers are drained
(.github/workflows/deploy-worker.yml): the deploy stops and the old workers keep serving. The reader is the build's own,
feature_flags.plan_driven. The value itself is never printed.

OMNI_CODEGEN_TOOLS (pricing.codegen_tools) is read here too, for the same reason: every build reads it before it knows the account.
OMNI_CODEGEN_TOOLS_COMPACT (pricing.codegen_tools_compact) too.
OMNI_TENANT_ISOLATION_CHECK (web_saas_tenant_isolation) and OMNI_BUSINESS_KIT (business_kit) likewise: off, owner or on.
"""
from __future__ import annotations

import sys


def _reach(read) -> str:
    """Whom a flag of off | owner | on reaches, by its own reader."""
    from .pricing import OWNER_ACCOUNT_ID
    return 'on' if read(None) else "owner: the owner's account only" if read(OWNER_ACCOUNT_ID) else 'off'


def main() -> int:
    from .feature_flags import plan_driven
    from .pricing import OWNER_ACCOUNT_ID, codegen_tools, codegen_tools_compact
    said, refused = [], []
    for title, name, read, on in (('plan flag', 'OMNI_PLAN_DRIVEN', plan_driven, "the plan drives the owner's builds"),
                                  ('compact code tools flag', 'OMNI_CODEGEN_TOOLS_COMPACT', codegen_tools_compact,
                                   "a small build's code writer gets the compact tools"),
                                  ('code tools flag', 'OMNI_CODEGEN_TOOLS', codegen_tools, "the owner's code writer gets its tools")):
        try:
            said.append(f'::notice title={title}::PASS {name} is ' + (f'owner: {on}' if read(OWNER_ACCOUNT_ID) else 'off'))
        except ValueError:                        # its text quotes the value, which came from a secret
            refused.append(f"::error title={title}::{name} is neither 'off' nor 'owner': every build would fail. Correct or remove "
                           'it in WORKER_ENV or WORKER_ENV_OVERRIDES and deploy again')
    from .web_saas_tenant_isolation import TENANT_FLAG, tenant_check_enabled
    try:
        said.append(f'::notice title=organisations flag::PASS {TENANT_FLAG} is ' + _reach(tenant_check_enabled))
    except ValueError:
        refused.append(f"::error title=organisations flag::{TENANT_FLAG} is none of 'off', 'owner' and 'on': no build could pass its "
                       'acceptance. Correct or remove it in WORKER_ENV or WORKER_ENV_OVERRIDES and deploy again')
    from .business_kit import FLAG as KIT_FLAG, enabled as kit_enabled
    try:
        said.append(f'::notice title=business kit flag::PASS {KIT_FLAG} is ' + _reach(kit_enabled))
    except ValueError:
        refused.append(f"::error title=business kit flag::{KIT_FLAG} is none of 'off', 'owner' and 'on': every build would fail. "
                       'Correct or remove it in WORKER_ENV or WORKER_ENV_OVERRIDES and deploy again')
    print('\n'.join(refused or said))
    return 1 if refused else 0


if __name__ == '__main__':
    sys.exit(main())
