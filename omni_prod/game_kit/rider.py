"""The `rider` game kind (game plan G4a): its definition, schema 148ai.game/3, checked before anything runs.

The model writes only enums, bounded whole numbers and short texts. The ground is a list of pieces from a closed list,
each with bounded whole-number sizes in tiles of 40 px; the collectibles are not in the definition at all: the engine
(rider.js, placeItems) puts them on the arcs a pilot really flies. As in schema.py nothing is repaired, clamped or
defaulted: an unknown key, a missing key, an unknown piece, a slope steeper than the limit or a gap with no run-up or no
landing is an error that names itself.
"""
from __future__ import annotations

from .schema import LANGS, PALETTE_KEYS, SCHEMA_V3, TEXT_KEYS, _HEX, InvalidGame, _int, _keys, _text

KIND = 'rider'
TOP_KEYS = {'schema', 'kind', 'title', 'lang', 'texts', 'palette', 'player', 'time_limit_s', 'sound', 'seed', 'tricks',
            'items', 'track'}
TRICK_IDS = ('backflip', 'frontflip', 'air_time')
# piece -> (allowed keys besides 'piece', len range in tiles, h range or None). A hill, a ramp or a slope may rise at most
# one tile for every two tiles of length (STEEP): steeper ground throws the rider off and is refused, not flattened.
PIECES = {
    'flat': ({'len'}, (2, 30), None),
    'hill': ({'len', 'h'}, (4, 20), (1, 4)),
    'slope': ({'len', 'h'}, (4, 20), (-4, 4)),
    'ramp': ({'len', 'h'}, (4, 12), (1, 4)),
    'bumps': ({'len'}, (4, 16), None),
    'gap': ({'len'}, (2, 4), None),
}
STEEP = 2
TRACK_LEN = (4, 40)
TRACK_MAX_TILES = 600
RUN_UP_TILES = 4         # a flat piece at least this long before every gap (speed to jump it) ...
LANDING_TILES = 6        # ... and after it (room to land)


def _piece(problems, where, p):
    if not isinstance(p, dict) or p.get('piece') not in PIECES:
        got = p.get('piece') if isinstance(p, dict) else p
        problems.append(f'{where}.piece must be one of {list(PIECES)}, got {got!r}')
        return None
    keys, (lo, hi), hr = PIECES[p['piece']]
    if not _keys(problems, where, p, keys | {'piece'}):
        return None
    if 'len' in p:
        _int(problems, f'{where}.len', p['len'], lo, hi)
    if hr and 'h' in p:
        _int(problems, f'{where}.h', p['h'], *hr)
        h = p['h']
        if isinstance(h, int) and not isinstance(h, bool):
            if h == 0:
                problems.append(f'{where}.h must not be 0 (use a flat piece)')
            elif isinstance(p.get('len'), int) and abs(h) * STEEP > p['len']:
                problems.append(f'{where} is too steep: {abs(h)} tiles up or down over {p["len"]} tiles '
                                f'(at most 1 in {STEEP})')
    return p


def _track(problems, track):
    if not isinstance(track, list) or not TRACK_LEN[0] <= len(track) <= TRACK_LEN[1]:
        problems.append(f'track must be a list of {TRACK_LEN[0]} to {TRACK_LEN[1]} pieces')
        return
    before = len(problems)
    pieces = [_piece(problems, f'track[{i}]', p) for i, p in enumerate(track)]
    if len(problems) > before:
        return
    total = sum(p['len'] for p in pieces)
    if total > TRACK_MAX_TILES:
        problems.append(f'track is {total} tiles long (at most {TRACK_MAX_TILES})')
    for end, i in (('start', 0), ('finish', -1)):
        if pieces[i]['piece'] != 'flat' or pieces[i]['len'] < RUN_UP_TILES:
            problems.append(f'the {end} of the track must be a flat piece of at least {RUN_UP_TILES} tiles')
    for i, p in enumerate(pieces):
        if p['piece'] != 'gap':
            continue
        before, after = pieces[i - 1] if i else None, pieces[i + 1] if i + 1 < len(pieces) else None
        if not before or before['piece'] != 'flat' or before['len'] < RUN_UP_TILES:
            problems.append(f'track[{i}] (a gap) needs a flat piece of at least {RUN_UP_TILES} tiles before it to jump from')
        if not after or after['piece'] != 'flat' or after['len'] < LANDING_TILES:
            problems.append(f'track[{i}] (a gap) needs a flat piece of at least {LANDING_TILES} tiles after it to land on')


def validate_rider(defn: object) -> dict:
    """Return the rider definition unchanged when it is playable; raise InvalidGame listing every problem otherwise."""
    problems: list[str] = []
    if not _keys(problems, 'game', defn, TOP_KEYS):
        raise InvalidGame(problems)
    if problems:
        raise InvalidGame(problems)
    if defn['schema'] != SCHEMA_V3:
        problems.append(f'schema must be {SCHEMA_V3!r}')
    if defn['kind'] != KIND:
        problems.append(f'kind must be {KIND!r} in a {SCHEMA_V3} definition, got {defn["kind"]!r}')
    _text(problems, 'title', defn['title'], 60)
    if defn['lang'] not in LANGS:
        problems.append(f'lang must be one of {sorted(LANGS)}, got {defn["lang"]!r}')
    if _keys(problems, 'texts', defn['texts'], set(TEXT_KEYS)):
        for k in TEXT_KEYS:
            if k in defn['texts']:
                _text(problems, f'texts.{k}', defn['texts'][k], 120)
    if _keys(problems, 'palette', defn['palette'], set(PALETTE_KEYS)):
        for k in PALETTE_KEYS:
            if k in defn['palette'] and not (isinstance(defn['palette'][k], str) and _HEX.match(defn['palette'][k])):
                problems.append(f'palette.{k} must be a colour like #1a2b3c')
    if _keys(problems, 'player', defn['player'], {'lives', 'power', 'grip', 'air_control'}):
        _int(problems, 'player.lives', defn['player'].get('lives'), 1, 5)
        for k in ('power', 'grip', 'air_control'):
            _int(problems, f'player.{k}', defn['player'].get(k), 1, 10)
    _int(problems, 'time_limit_s', defn['time_limit_s'], 20, 300)
    _int(problems, 'seed', defn['seed'], 1, 2 ** 31 - 1)
    if not isinstance(defn['sound'], bool):
        problems.append('sound must be true or false')
    tricks = defn['tricks']
    if not isinstance(tricks, list) or not 1 <= len(tricks) <= len(TRICK_IDS):
        problems.append(f'tricks must be a list of 1 to {len(TRICK_IDS)}')
    else:
        seen = set()
        for i, t in enumerate(tricks):
            if not _keys(problems, f'tricks[{i}]', t, {'id', 'label', 'points'}):
                continue
            if t['id'] not in TRICK_IDS:
                problems.append(f'tricks[{i}].id must be one of {list(TRICK_IDS)}, got {t["id"]!r}')
            elif t['id'] in seen:
                problems.append(f'tricks[{i}].id {t["id"]!r} is listed twice')
            seen.add(t['id'])
            _text(problems, f'tricks[{i}].label', t['label'], 24)
            _int(problems, f'tricks[{i}].points', t['points'], 10, 1000)
    if _keys(problems, 'items', defn['items'], {'per_jump', 'points'}):
        _int(problems, 'items.per_jump', defn['items'].get('per_jump'), 1, 7)
        _int(problems, 'items.points', defn['items'].get('points'), 10, 500)
    _track(problems, defn['track'])
    if problems:
        raise InvalidGame(problems)
    return defn
