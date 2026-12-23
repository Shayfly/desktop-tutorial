"""Deploy check: the worker's OMNI_PLAN_DRIVEN is a value the worker knows (python -m omni_prod.plan_flag_check).

An unknown value (the old '1' included) ends every build by name, other customers' too. It can sit in the worker secret,
which nobody can read, so this runs in the new image with the new environment BEFORE the workers are drained
(.github/workflows/deploy-worker.yml): the deploy stops and the old workers keep serving. The reader is the build's own,
feature_flags.plan_driven. The value itself is never printed.
"""
from __future__ import annotations

import sys


def main() -> int:
    from .feature_flags import plan_driven
    from .pricing import OWNER_ACCOUNT_ID
    try:
        on = plan_driven(OWNER_ACCOUNT_ID)
    except ValueError:                            # its text quotes the value, which came from a secret
        print("::error title=plan flag::OMNI_PLAN_DRIVEN is neither 'off' nor 'owner': every build would fail. Correct or remove "
              'it in WORKER_ENV or WORKER_ENV_OVERRIDES and deploy again')
        return 1
    print('::notice title=plan flag::PASS OMNI_PLAN_DRIVEN is ' + ("owner: the plan drives the owner's builds" if on else 'off'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
