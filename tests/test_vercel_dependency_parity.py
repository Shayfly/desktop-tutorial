"""Vercel installs pyproject.toml; CI and the Dockerfiles install requirements-production.txt;
verify.yml installs requirements.txt. All three must pin the same packages.

2026-12-06: Pillow, vtracer, fonttools and numpy were only in requirements.txt. CI was green and
production crashed on POST /logo/offer with "No module named 'PIL'" (brand_logo/kit.py:21).
"""
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _requirements(name="requirements.txt"):
    lines = (ROOT / name).read_text().splitlines()
    return {l.strip() for l in lines if l.strip() and not l.strip().startswith("#")}


def _pyproject():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text())
    return set(data["project"]["dependencies"])


class VercelDependencyParityTests(unittest.TestCase):
    def test_pyproject_pins_exactly_the_requirements(self):
        self.assertEqual(_pyproject(), _requirements())

    def test_pyproject_pins_exactly_the_production_requirements(self):
        self.assertEqual(_pyproject(), _requirements("requirements-production.txt"))

    def test_the_logo_libraries_reach_vercel(self):
        names = {re.split(r"[=\[]", d)[0].lower() for d in _pyproject()}
        for pkg in ("pillow", "vtracer", "fonttools", "numpy"):
            self.assertIn(pkg, names)


if __name__ == "__main__":
    unittest.main()
