"""Deploy check: the worker's own catalog can serve the owner's stage plan (python -m omni_prod.stage_catalog_check).

write-env.sh keeps an OMNI_MODEL_CATALOG_JSON that the worker secret already sets. When the plan names a model that such an
older catalog does not have, every build of the owner fails before its first model call. This runs in the new image with the
new environment BEFORE the workers are drained (.github/workflows/deploy-worker.yml), so the deploy stops instead and the
old workers keep serving. It binds the real plan to the real gateway, the same call a build makes; no model is called.
Prints model names only, never a value.
"""
from __future__ import annotations

import json
import os
import sys


def _remedy(plan) -> str:
    """What to do, by cause: an entry the catalog lacks, or an entry whose key is not set (the secret's NAME, no value)."""
    # the parsed catalog keeps no name for an entry without a key; this text has already passed that parser
    entries = {str(e.get('name')): str(e.get('api_key_env')) for e in json.loads(os.environ.get('OMNI_MODEL_CATALOG_JSON') or '[]')}
    needed = plan.required_models()
    keys = sorted({entries[n] for n in needed if n in entries and not (os.environ.get(entries[n]) or '').strip()})
    steps = []
    if any(n not in entries for n in needed):
        steps.append('Not in the catalog: remove OMNI_MODEL_CATALOG_JSON from WORKER_ENV and WORKER_ENV_OVERRIDES (the '
                     'repository catalog is then used)')
    if keys:
        steps.append('In the catalog without a key: set the secret ' + ', '.join(keys))
    return '; '.join(steps or ['Every entry and key is present: check the entry is not retired or blocked']) + '. Then deploy again'


def main() -> int:
    from .model_catalog import load_model_catalog
    from .model_gateway import ModelGatewayError
    from .model_policy import ModelUsePolicy
    from .routed_gateway import RoutedModelGateway
    from .stage_routing import MEASUREMENT_PLAN, StagePlan, stage_routing_mode
    try:
        if stage_routing_mode() != 'owner':
            print('::notice title=stage catalog::PASS OMNI_STAGE_ROUTING is off; no model is required')
            return 0
        plan = StagePlan(dict(MEASUREMENT_PLAN))
        RoutedModelGateway(ranked=load_model_catalog(), policy=ModelUsePolicy()).bind_stage_routing(plan)
    except ModelGatewayError as exc:              # its text is the missing models' names
        print(f'::error title=stage catalog::{exc}. {_remedy(plan)}')
        return 1
    except Exception as exc:                      # the text of a parse error may quote the environment: the type only
        print(f'::error title=stage catalog::the catalog or OMNI_STAGE_ROUTING is not usable: {type(exc).__name__}')
        return 1
    print('::notice title=stage catalog::PASS every model of the plan is in the worker catalog with a key: '
          + ' '.join(plan.required_models()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
