"""Put stand-in modules in sys.modules for one `with` block, and take back ONLY those (2026-11-30).

Why not unittest.mock.patch.dict on sys.modules: on exit it restores the WHOLE dict to its snapshot, so every module
first imported inside the block is dropped from sys.modules while the package attribute (`omni_prod.build_incidents`)
still points at it. A later test that does `from omni_prod import build_incidents` then holds a different object from the
one `from .build_incidents import ...` finds in sys.modules, and patching the first changes nothing for the code under
test. Found on main e05ecb8 (shard 3 of v24-ci): tests/test_worker_entrypoint.py ran worker.main() inside such a block
and dropped omni_prod.build_incidents; the three WorkerEntry tests of tests/test_build_incidents.py then failed. This
helper restores exactly the keys it set; a module imported meanwhile stays imported.
"""
from __future__ import annotations

import sys
from contextlib import contextmanager

_ABSENT = object()


@contextmanager
def fake_modules(mapping: dict):
    """sys.modules[name] = value for each item (a value of None blocks the import, as in sys.modules); on exit each
    name goes back to what it was before (or is removed if it was absent). Nothing else in sys.modules is touched."""
    before = {name: sys.modules.get(name, _ABSENT) for name in mapping}
    sys.modules.update(mapping)
    try:
        yield
    finally:
        for name, old in before.items():
            if old is _ABSENT:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old
