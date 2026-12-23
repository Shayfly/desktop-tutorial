"""Deploy check: the worker's own catalog can serve the owner's stage plan (python -m omni_prod.stage_catalog_check).

write-env.sh keeps an OMNI_MODEL_CATALOG_JSON that the worker secret already sets. When the plan names a model that such an
older catalog does not have, every build of the owner fails before its first model call. This runs in the new image with the
new environment BEFORE the workers are drained (.github/workflows/deploy-worker.yml), so the deploy stops instead and the
old workers keep serving. It binds the real plan to the real gateway, the same call a build makes; no model is called.
Prints model names only, never a value.
"""
from __future__ import annotations

import sys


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
        print(f'::error title=stage catalog::{exc}. If OMNI_MODEL_CATALOG_JSON is set in WORKER_ENV or '
              'WORKER_ENV_OVERRIDES, remove it (the repository catalog is then used) and deploy again')
        return 1
    except Exception as exc:                      # the text of a parse error may quote the environment: the type only
        print(f'::error title=stage catalog::the catalog or OMNI_STAGE_ROUTING is not usable: {type(exc).__name__}')
        return 1
    print('::notice title=stage catalog::PASS every model of the plan is in the worker catalog with a key: '
          + ' '.join(plan.required_models()))
    return 0


if __name__ == '__main__':
    sys.exit(main())
