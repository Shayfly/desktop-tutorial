"""Collect the fast suite in one walk of tests/ (loaded by scripts/test_fast.sh with -p).

pytest walks the whole tests folder again for every file named on its command line: 127 names times 865 entries were 109,855
path checks and most of the suite's time, so a slow runner went over the 30 s budget with every test green (#942,
2026-12-24: 31,455 ms, 31,253 ms, 31,565 ms). Here pytest gets the folder once and this plugin leaves only the listed files.
It never runs less than the list says: a listed file that does not exist, or that pytest did not collect, is a usage error (exit 4)."""
from pathlib import Path

import pytest

LIST = 'tests/fast_suite.txt'


def listed(root: Path) -> list[Path]:
    lines = (root / LIST).read_text(encoding='utf-8').splitlines()
    return [root / l.strip() for l in lines if l.strip() and not l.lstrip().startswith('#')]


class OnlyTheListedFiles:
    def __init__(self, root: Path):
        self.root, self.files, self.collected = root, set(listed(root)), set()
        self.folders = {p for f in self.files for p in f.parents}
        self.refuse('does not exist', {f for f in self.files if not f.is_file()})
        if not self.files:
            raise pytest.UsageError(f'{LIST} lists no file')

    def refuse(self, why: str, files: set) -> None:
        if files:
            raise pytest.UsageError('; '.join(f'{LIST}: {f.relative_to(self.root).as_posix()} {why}' for f in sorted(files)))

    def pytest_ignore_collect(self, collection_path):
        return None if collection_path in self.files or collection_path in self.folders else True

    def pytest_pycollect_makemodule(self, module_path):
        self.collected.add(module_path)

    def pytest_collection_finish(self):
        self.refuse('is listed and was not collected', self.files - self.collected)


def pytest_configure(config):
    config.pluginmanager.register(OnlyTheListedFiles(config.rootpath), 'only-the-listed-files')
