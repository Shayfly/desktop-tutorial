"""A7 through the REAL production wrapper at the rehearsal's G-APPLE site (rehearsal.run).

The same proof as tests/test_a7_review_wrapper.py, for the third production site. It is a file of its own because
rehearsal.run imports investor_app, and so fastapi: in the package-less container its two tests fail on that import
alone, so they are in tests/needs_env.txt (measured 2026-11-25 with fastapi, psycopg, psycopg_pool, boto3 and botocore
hidden by a usercustomize import blocker), like the existing rehearsal tests of tests/test_rehearsal_installs_the_request.py.

Real path: rehearsal.run with its components patched (the engine's build stops before any model call), the worker's
RoutedModelGateway over infra/worker-host/model-catalog.json, the real G-APPLE reviewer; only urllib.request.urlopen is
replaced. Mutations: tests/negative_controls/a7_port.json (NC-B3)."""
from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from omni_prod.g_apple import reviewers
from tests.test_a7_review_wrapper import REQUEST, SHOTS, assert_a7_served, assert_review_unchanged


class Stop(Exception):
    pass


def rehearsal_site(routed):
    """The G-APPLE gateway the rehearsal installs (rehearsal.run), right before its build."""
    from omni_prod import rehearsal

    class Inner:
        def execute(self, *, repository, spec):
            raise AssertionError('not reached')

    def build(prompt):
        raise Stop('the build itself is not part of this test')
    engine = SimpleNamespace(executor=Inner(), architect=None, build=build)
    with mock.patch('omni_prod.investor_app._live_components', return_value=(engine, routed)):
        report = rehearsal.run(REQUEST)
    assert 'g_apple_error' not in report, report.get('g_apple_error')
    gateway = engine.apple_gate.gateway
    return lambda: reviewers.review(gateway, 'typography_layout', SHOTS)


class TheRehearsalSiteRoutesA7AsVisualReview(unittest.TestCase):
    def test_rehearsal_g_apple_site_flag_on(self):
        assert_a7_served(self, rehearsal_site)

    def test_rehearsal_g_apple_site_flag_off(self):
        assert_review_unchanged(self, rehearsal_site)


if __name__ == '__main__':
    unittest.main()
