"""Strict KLE geometry and automatic matrix allocation for wired STM32 boards."""
from decimal import Context, Decimal, DecimalException, localcontext
import hashlib
import re

from .kle import COSMETIC, META, document, number

PROFILE = 'stm32f072-mx-mini-e-udb-c5'
ROW_PINS = ('B0', 'B1', 'B2', 'B10', 'B11', 'B12', 'B13', 'B14')
COL_PINS = ('A0', 'A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'A7',
            'A15', 'B3', 'B4', 'B5', 'B6', 'B7', 'B13', 'B14',
            'B15', 'C13', 'C14', 'C15', 'F0')
WIDTHS = {Decimal(str(v)) for v in (1, 1.25, 1.5, 1.75, 2, 2.25, 2.75, 3, 6.25)}


def dense_matrix(cfg):
    """The ordinary A/B banks have no spare GPIO for a blocked outlet."""
    layout = cfg.get("layout", {})
    if cfg.get("profile") != PROFILE or layout.get("matrix_style") != "ordered":
        return False
    gpio = layout["gpio"]
    regular = {pin for pin in ROW_PINS + COL_PINS if pin[0] in "AB"}
    return len(gpio["rows"]) + len(gpio["cols"]) >= len(regular)


def matrix_gpio_pool(cfg):
    """Only enable spare F072CB GPIOs on the verified package and pin map."""
    allowed = set(ROW_PINS + COL_PINS)
    if not dense_matrix(cfg):
        return allowed
    chip = next(part for part in cfg["parts"] if part["ref"] == "U_MCU")
    if chip.get("value") != "STM32F072CBT6":
        return allowed
    gpio = cfg["layout"]["gpio"]
    for pin, number in (("A8", "29"), ("A9", "30"), ("A10", "31")):
        if cfg["mcu_gpio_pads"].get(pin) != number:
            continue
        if pin in gpio["rows"] or pin in gpio["cols"] or number in chip.get("no_connect", ()):
            allowed.add(pin)
    return allowed


def mm(value):
    nm = value * 19050000
    if nm != nm.to_integral_value():
        raise ValueError('Key coordinate is finer than the native nanometre grid')
    return float(nm / 1000000)


def parse_layout(kle_text, configuration, *, matrix_style="standard"):
    """Validate an explicit sidecar, including when replaying a generated one."""
    return resolve_layout(kle_text, configuration, matrix_style=matrix_style)[0]


def resolve_layout(kle_text, configuration=..., *, matrix_style="standard", rgb=False):
    """Return the layout and its reproducible config. Only omission enables inference."""
    if matrix_style not in ('standard', 'ordered'):
        raise ValueError('Unknown matrix style')
    if type(rgb) is not bool:
        raise ValueError('RGB selection must be boolean')
    if configuration is not ... and rgb:
        raise ValueError('Choose --config or --rgb. An explicit config already sets RGB.')
    if configuration is not ...:
        _validate_config(configuration)
    with localcontext(Context(prec=32)):
        try:
            rows = document(kle_text, magnitude=360)
            keys, nr = _geometry(rows)
            if configuration is ...:
                from .keyboard_keymap import infer_keycodes
                metadata = rows[0] if isinstance(rows[0], dict) else {}
                name = metadata.get('name')
                if not isinstance(name, str) or not name.strip() or not re.fullmatch(r'[\w .()+%-]{1,80}', name):
                    name = f"SmilePCB {len(keys)}"
                configuration = dict(schema=1, name=name.strip(), profile=PROFILE,
                                     rgb=rgb, keycodes=infer_keycodes(keys))
                _validate_config(configuration)
            codes = configuration['keycodes']
            if len(codes) != len(keys):
                raise ValueError('Provide one keycode per serialized KLE key')
            for key, code in zip(keys, codes):
                key['keycode'] = code
            return _layout(kle_text, configuration, matrix_style, keys, nr), configuration
        except DecimalException as error:
            raise ValueError('Unsupported coordinate precision') from error


def _validate_config(config):
    if not isinstance(config, dict) or set(config) != {'schema', 'name', 'profile', 'keycodes', 'rgb'}:
        raise ValueError('Configuration requires schema, name, profile, keycodes and rgb')
    if type(config['schema']) is not int or config['schema'] != 1 or config['profile'] != PROFILE:
        raise ValueError('Unsupported keyboard schema or hardware profile')
    if not isinstance(config['name'], str) or not 1 <= len(config['name']) <= 80:
        raise ValueError('Keyboard name must contain 1 to 80 characters')
    if type(config['rgb']) is not bool:
        raise ValueError('RGB selection must be boolean')
    codes = config['keycodes']
    if not isinstance(codes, list) or any(not isinstance(c, str) or not re.fullmatch(r'KC_[A-Z0-9_]{1,32}', c) for c in codes):
        raise ValueError('Provide safe, explicit QMK KC_ identifiers')


def _geometry(rows):
    if not isinstance(rows, list) or not 1 <= len(rows) <= 129:
        raise ValueError('Expected bounded complete KLE JSON')
    y = Decimal(0)
    rx = ry = Decimal(0)
    angle = 0
    poses = []
    raw = []
    row_index = 0
    for ri, row in enumerate(rows):
        if isinstance(row, dict):
            if ri or set(row) - META:
                raise ValueError('Unsupported KLE metadata')
            continue
        if not isinstance(row, list) or not row or not isinstance(row[-1], str):
            raise ValueError('Each KLE row must end in a key')
        x = rx
        width = height = Decimal(1)
        column = 0
        for offset, item in enumerate(row):
            if isinstance(item, str):
                if len(item) > 256:
                    raise ValueError('Key legend is too long')
                raw.append((x, y, width, height, row_index, column, item))
                poses.append((rx, ry, angle))
                column += 1
                x += width
                width = height = Decimal(1)
                if len(raw) > 128:
                    raise ValueError('At most 128 keys are supported')
                continue
            if not isinstance(item, dict) or set(item) - ({'x', 'y', 'w', 'h', 'r', 'rx', 'ry'} | COSMETIC):
                raise ValueError('Unsupported KLE property or compound key')
            if offset and {'rx', 'ry', 'r'}.intersection(item):
                raise ValueError('Rotation must start a KLE row')
            if 'rx' in item or 'ry' in item:
                x = rx = number(item.get('rx', rx))
                y = ry = number(item.get('ry', ry))
            if 'r' in item:
                value = item['r']
                if type(value) not in (int, Decimal) or abs(value) > 360:
                    raise ValueError('Invalid KLE rotation')
                angle = (float(value) + 180) % 360 - 180
            for field, value in item.items():
                if field in ('r', 'rx', 'ry'):
                    continue
                if field in ('x', 'y', 'w', 'h'):
                    value = number(value)
                    if field == 'x': x += value
                    elif field == 'y': y += value
                    elif field == 'w':
                        if value not in WIDTHS: raise ValueError('Unsupported MX key width')
                        width = value
                    else:
                        if value not in (1, 2): raise ValueError('Unsupported MX key height')
                        height = value
                elif field in ('c', 't', 'p'):
                    if not isinstance(value, str) or len(value) > 256: raise ValueError('Invalid cosmetic string')
                elif field == 'n':
                    if type(value) is not bool: raise ValueError('Invalid nub flag')
                elif field == 'fa':
                    if not isinstance(value, list) or len(value) > 12: raise ValueError('Invalid legend sizes')
                    for v in value: number(v)
                else:
                    number(value)
            number(x); number(y)
        row_index += 1
        y += 1
    if not raw:
        raise ValueError('Provide one keycode per serialized KLE key')
    if any(rx or ry or angle for rx, ry, angle in poses):
        from .key_pose import rotated_keys
        return rotated_keys(raw, poses)
    origin_x = min(v[0] for v in raw)
    origin_y = min(v[1] for v in raw)
    keys = []
    for index, (x, y, width, height, r, c, label) in enumerate(raw):
        x -= origin_x; y -= origin_y
        if width != 1 and height != 1:
            raise ValueError('Compound wide and tall keys are unsupported')
        if x + width > 32 or y + height > 10:
            raise ValueError('Keyboard exceeds the supported 32u by 10u envelope')
        for previous in keys:
            px, py = map(Decimal, map(str, previous['position_u']))
            pw, ph = map(Decimal, map(str, previous['size_u']))
            if x < px + pw and x + width > px and y < py + ph and y + height > py:
                raise ValueError('Overlapping key envelopes')
        keys.append({'id': index + 1, 'matrix': [r, c], 'position_u': [float(x), float(y)],
                     'size_u': [float(width), float(height)],
                     'center_mm': [mm(x + width / 2), mm(y + height / 2)],
                     'label': label})
    return keys, row_index


def _layout(text, config, matrix_style, keys, nr):
    from .keyboard_matrix import align_matrix_columns
    nc = align_matrix_columns(keys,nr,ordered=matrix_style == "ordered")
    if nr > len(ROW_PINS): raise ValueError('Too many electrical rows')
    row_pins = list(ROW_PINS[:nr])
    columns = [pin for pin in COL_PINS if pin not in row_pins]
    if nc > len(columns): raise ValueError('Insufficient reserved STM32 GPIOs')
    width = max(Decimal(str(k['position_u'][0])) + Decimal(str(k['size_u'][0])) for k in keys)
    height = max(Decimal(str(k['position_u'][1])) + Decimal(str(k['size_u'][1])) for k in keys)
    if 'bounds_u' in keys[0]:
        sizes = [round(19.05 * max(k['bounds_u'][j] for k in keys), 6) for j in (2, 3)]
    else:
        sizes = [mm(width), mm(height)]
    chain = [k['id'] for r in range(nr) for k in sorted(
        (k for k in keys if k['matrix'][0] == r), key=lambda k: k['center_mm'][0], reverse=bool(r % 2))]
    return {**({'matrix_style': matrix_style} if matrix_style != 'standard' else {}),
            'name': config['name'], 'profile': PROFILE, 'rgb': config['rgb'], 'keys': keys,
            'rows': nr, 'cols': nc, 'size_mm': sizes, 'rgb_order': chain,
            'gpio': {'rows': row_pins, 'cols': columns[:nc], 'rgb_data': 'B8', 'rgb_enable': 'B9',
                     'rgb_output_enable': 'F1'},
            'kle_sha256': hashlib.sha256(text.encode()).hexdigest()}
