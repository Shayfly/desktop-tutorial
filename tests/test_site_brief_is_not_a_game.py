"""A site brief that only MENTIONS a game is no game request (the owner's live test, 2026-11-30, a content site for
"גלידה של מאיה"): no game target, no 3D model, no texture, no audio. A real game request still is one."""
from omni_prod.intake.families import is_game_request
from omni_prod.media_pipeline import AssetKind
from omni_prod.universal_brain import OmniUniversalBrain
from omni_prod.unified_engine import UnifiedPromptPlanner

SITE = ("תבנה לי אתר תדמית לגלידה של מאיה.\nפעולה ראשית: כפתור '🎮 שחקו אצלנו' שמוביל לעמוד המשחק. "
        "הקישור יתווסף אחרי שהמשחק ייבנה.\nשעות: 10:00-22:00")
GAME_KINDS = {AssetKind.MODEL3D, AssetKind.TEXTURE, AssetKind.AUDIO}


def _kinds(decision):
    return {r.kind for r in decision.creative.requests}


def test_site_brief_has_no_game_target():
    assert 'game3d' not in UnifiedPromptPlanner().plan(SITE).targets
    assert not is_game_request(SITE)


def test_site_brief_plans_no_game_assets():
    d = OmniUniversalBrain().decide(SITE)
    assert not (_kinds(d) & GAME_KINDS)
    assert AssetKind.ICON not in _kinds(d)          # nor a game's product icon (2026-12-20: a 2D game asks for no 3D, so the icon is what tells it apart)
    assert 'target.game.3d' not in d.capabilities.target_keys


def test_real_game_request_is_still_a_game():
    msg = 'תבנה לי משחק פלטפורמה לילדים'
    assert is_game_request(msg)
    assert 'game3d' in UnifiedPromptPlanner().plan(msg).targets
    # 2026-12-20 ("שליח הכוכבים"): a game that does not ask for 3D is built by the 2D game kit, which synthesizes its own sound: it is a
    # game (its icon is planned) and asks for no 3D model, texture or generated sound. A game that asks for 3D keeps all three.
    kinds = _kinds(OmniUniversalBrain().decide(msg))
    assert AssetKind.ICON in kinds
    assert not (kinds & GAME_KINDS)
    # the owner, 2026-12-20: games are 2D for now -- a 3D platform game asks for none of the three; a 3D scene (no game) still does
    assert not (_kinds(OmniUniversalBrain().decide('תבנה לי משחק פלטפורמה תלת ממדי לילדים')) & GAME_KINDS)
    assert GAME_KINDS <= _kinds(OmniUniversalBrain().decide('תבנה לי סצנה תלת ממדית של חדר ילדים'))
