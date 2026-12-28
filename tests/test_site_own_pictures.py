"""The customer's own picture standing in a picture's place counts as that picture (the gate's name and change checks)."""
from omni_prod.site_content import full_page as FP

ENGINE = 'assets/148ai-gen-1.webp'
OWN = 'assets/148ai-own-1.webp'
FILES = {'public/index.html': '', ENGINE: 'x', OWN: 'x'}
ASSETS = [{'id': 'hero', 'file': ENGINE}]
SITE = {'assets': ASSETS}


def img(src, mark=' data-148-own="0123456789ab"'):
    return f'<img{mark} data-148-asset="hero" src="{src}" alt="x">'


def both(html, files=FILES):
    return FP.name_findings(html, [], ASSETS, files) + FP.change_findings(html, SITE, None, files)


def test_an_own_picture_in_a_pictures_place_is_that_picture():
    for src in (OWN, '/' + OWN):
        assert both(img(src)) == []


def test_one_place_replaced_and_another_left_is_not_two_pictures():
    assert both(img(OWN) + img(ENGINE, '')) == []


def test_a_mark_with_no_such_file_is_nothing():
    for html, files in ((img(OWN), {ENGINE: 'x'}), (img(OWN, ''), FILES), (img('assets/other.webp'), FILES)):
        found = both(html, files)
        assert any('is not on the page' in f for f in found) and any('another picture' in f for f in found), found


class _Passed:
    passed, failures = True, ()


class _Inner:
    def execute(self, *, repository, spec):
        return _Passed()


def test_the_gate_hands_both_checks_the_repository(monkeypatch):
    monkeypatch.setattr(FP, 'check', lambda *a: [])
    monkeypatch.setattr(FP.FullPageGate, 'tried', lambda self, *a: [])
    gate = FP.FullPageGate(_Inner(), {}, {}, None, None, names=lambda: ([], ASSETS, None),
                           changed=lambda html, files: FP.change_findings(html, SITE, None, files))
    assert gate.execute(repository={**FILES, 'public/index.html': img(OWN)}, spec=None).passed
