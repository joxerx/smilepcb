"""Conservative inference of a single US QMK layer from KLE legends."""
from decimal import Decimal
from string import ascii_uppercase, digits


# Only emit known QMK tokens. A legend is display text, never C source.
_NAMES = {
    'ESC': 'escape', 'BSPC': 'backspace bksp ⌫', 'TAB': '⇥', 'CAPS': 'capslock',
    'ENT': 'enter return ↵ ⏎', 'SPC': 'space spacebar', 'APP': 'menu application',
    'GRV': 'grave \x60', 'MINS': 'minus -', 'EQL': 'equal =', 'LBRC': '[',
    'RBRC': ']', 'BSLS': 'backslash \\', 'SCLN': 'semicolon ;', 'QUOT': "quote '",
    'COMM': 'comma ,', 'DOT': 'period .', 'SLSH': 'slash /', 'LEFT': '←',
    'RGHT': 'right →', 'UP': '↑', 'DOWN': '↓', 'PSCR': 'prtsc prtscr printscreen',
    'SCRL': 'scrolllock', 'PAUS': 'pause break', 'INS': 'insert', 'DEL': 'delete ⌦',
    'PGUP': 'pageup', 'PGDN': 'pagedown pgdown', 'HOME': '', 'END': '',
    'NUM': 'numlock', 'RALT': 'altgr', 'NO': '',
}
_MODIFIERS = {'CTL': 'ctrl control ctl ⌃', 'SFT': 'shift sft ⇧',
              'ALT': 'alt option opt ⌥', 'GUI': 'win windows gui super cmd command ⌘'}
_CODES = {s.lower(): s for s in [*ascii_uppercase, *digits, *(f'F{i}' for i in range(1, 25))]}
for code, words in _NAMES.items():
    _CODES[code.lower()] = code
    _CODES.update(dict.fromkeys(words.split(), code))
_SIDED = {}
for code, words in _MODIFIERS.items():
    for word in words.split():
        _SIDED[word] = code
        for side in ('left', 'right'):
            _CODES[side + word] = _CODES[side[0] + word] = side[0].upper() + code
_SHIFTED = {frozenset((base, shifted)): _CODES[base]
            for base, shifted in zip("\x601234567890-=[]\\;',./", '~!@#$%^&*()_+{}|:"<>?')}

# A Num Lock key anchors a conventional keypad. Match both position and legend
# so the main block's Enter, navigation keys, and number row stay independent.
_PAD = {
    (1, 0): ('PSLS', '/'), (2, 0): ('PAST', '*'), (3, 0): ('PMNS', '-'),
    (3, 1): ('PPLS', '+'), (3, 3): ('PENT', 'enter return ent'),
    (0, 4): ('P0', '0 ins insert'), (2, 4): ('PDOT', '. del delete'),
}
for digit, nav in enumerate(('end', '↓ down', 'pgdn pagedown', '← left', '',
                             '→ right', 'home', '↑ up', 'pgup pageup'), 1):
    _PAD[(digit - 1) % 3, 3 - (digit - 1) // 3] = (f'P{digit}', f'{digit} {nav}')
_EXPLICIT = set(_CODES.values()) | {code for code, _ in _PAD.values()}


def _code(key, labels, middle, pads):
    x, y = key['position_u']
    width, _ = key['size_u']
    if not labels:
        return 'SPC' if width == 6.25 else 'NO'
    for px, py in pads:
        # KLE positions were serialized from decimal units. Subtract in the
        # same units so fractional origins still land on exact keypad cells.
        cell = _PAD.get((Decimal(str(x)) - Decimal(str(px)),
                         Decimal(str(y)) - Decimal(str(py))))
        if cell:
            code, aliases = cell
            words = aliases.split()
            if labels <= set(words) and (words[0] in labels or code == 'PENT'):
                return code
    if len(labels) > 1:
        if labels == {'pause', 'break'}:
            return 'PAUS'
        return _SHIFTED.get(labels, 'NO')
    name = next(iter(labels))
    if name.startswith('kc_'):
        token = name[3:].upper()
        return token if token in _EXPLICIT else 'NO'
    if name in _SIDED:
        return ('L' if x + width / 2 <= middle else 'R') + _SIDED[name]
    return _CODES.get(name, 'NO')


def infer_keycodes(keys):
    """Keep serialized key order, even when electrical columns are reassigned."""
    legends = [frozenset(''.join(line.lower().split()) for line in k['label'].splitlines()
                         if line.strip()) for k in keys]
    pads = [k['position_u'] for k, labels in zip(keys, legends)
            if labels in ({'numlock'}, {'kc_num'})]
    middle = max(k['position_u'][0] + k['size_u'][0] for k in keys) / 2
    for key, labels in zip(keys, legends):
        width = key['size_u'][0]
        if width == 6.25 and (not labels or labels <= {'space', 'spacebar', 'spc', 'kc_spc'}):
            middle = key['position_u'][0] + width / 2
            break
    return ['KC_' + _code(k, labels, middle, pads) for k, labels in zip(keys, legends)]
