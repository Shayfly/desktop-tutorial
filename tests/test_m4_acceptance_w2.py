"""The second part of acceptance test W (2026-12-25): the same test, the same deadline, the other modules of the same list.
A file of its own because the CI shards place whole files, so the two parts run in different jobs. The cut is made by
scripts/acceptance_w_parts.py; tests/test_acceptance_w_parts.py proves that the parts together are the whole list."""
import unittest

from tests import test_m4_acceptance as acceptance


class AcceptanceWSecondPart(acceptance.AcceptanceW):
    PART = 1


if __name__ == '__main__':
    unittest.main()
