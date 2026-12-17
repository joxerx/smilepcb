import json
from pathlib import Path
import sys

import pytest

from smilepcb import cli
from smilepcb.keyboard_layout import parse_layout, resolve_layout


@pytest.mark.parametrize("fixture", ["ansi61", "compact68", "st40-grid48"])
def test_packaged_layout_recovers_explicit_keymap(fixture):
    root = Path(__file__).parents[1] / "smilepcb/stm32/inputs" / fixture
    kle = (root / "layout.kle.json").read_text()
    expected = json.loads((root / "keyboard.json").read_text())
    layout, config = resolve_layout(kle, rgb=expected["rgb"], matrix_style="ordered")
    assert dict(config, name=expected["name"]) == expected
    assert parse_layout(kle, config, matrix_style="ordered") == layout
    assert dict(layout, name=expected["name"]) == parse_layout(kle, expected, matrix_style="ordered")


def test_kle_ng_shift_pairs_spaced_legends_and_modifiers():
    rows = [{"name": "Custom 60"}, ["~\n\140", "!\n1", "2\n@", "|\n\\", "Back Space"],
            ["Caps Lock", "a", ":\n;", "?\n/", "Return"],
            ["Ctrl", "Alt", {"w": 6.25}, "", "Alt", "Ctrl", "Left Shift", "→"]]
    layout, config = resolve_layout(json.dumps(rows))
    assert config["name"] == "Custom 60"
    assert config["rgb"] is False
    assert config["keycodes"] == [
        "KC_GRV", "KC_1", "KC_2", "KC_BSLS", "KC_BSPC",
        "KC_CAPS", "KC_A", "KC_SCLN", "KC_SLSH", "KC_ENT",
        "KC_LCTL", "KC_LALT", "KC_SPC", "KC_RALT", "KC_RCTL", "KC_LSFT", "KC_RGHT"]
    assert [k["keycode"] for k in layout["keys"]] == config["keycodes"]


@pytest.mark.parametrize("offset, expected", [(1.1, "KC_PPLS"), (1.101, "KC_NO")])
def test_keypad_respects_fractional_layout_origins(offset, expected):
    rows = [["Esc", {"x": 0.1}, "Num Lock", "/", "*", "-"],
            [{"x": offset}, "7\nHome", "8\n↑", "9\nPgUp", "+"]]
    _, config = resolve_layout(json.dumps(rows))
    assert config["keycodes"][-1] == expected


def test_keypad_uses_physical_position_not_key_order():
    rows = [["1", "Num Lock", "/", "*", "-"],
            ["Enter", "7\nHome", "8\n↑", "9\nPgUp", {"h": 2}, "+"],
            ["/", "4\n←", "5", "6\n→"],
            ["-", "1\nEnd", "2\n↓", "3\nPgDn", {"h": 2}, "Enter"],
            [".", {"w": 2}, "0\nIns", ".\nDel"]]
    _, config = resolve_layout(json.dumps(rows))
    assert config["keycodes"] == [
        "KC_1", "KC_NUM", "KC_PSLS", "KC_PAST", "KC_PMNS",
        "KC_ENT", "KC_P7", "KC_P8", "KC_P9", "KC_PPLS",
        "KC_SLSH", "KC_P4", "KC_P5", "KC_P6",
        "KC_MINS", "KC_P1", "KC_P2", "KC_P3", "KC_PENT",
        "KC_DOT", "KC_P0", "KC_PDOT"]


def test_untrusted_or_ambiguous_legends_do_not_become_c_expressions():
    labels = ["", "0,0", "Fn", "MO(1)", "KC_FAKE", "A\nB", "A);", "ß", "KC_A"]
    _, cfg = resolve_layout(json.dumps([labels]))
    assert cfg["keycodes"] == ["KC_NO"] * 8 + ["KC_A"]


@pytest.mark.parametrize("invalid", ['[["A"],]', '{"keys":[]}', '[["A",{"r":15},"B"]]',
                                    '[[{"x2":-1},"Enter"]]', '[["A",{"x":-1},"B"]]'])
def test_inference_preserves_input_validation(invalid):
    with pytest.raises(ValueError):
        resolve_layout(invalid)


def test_explicit_config_wins_even_for_unknown_legends():
    kle = '[["Fn"]]'
    _, config = resolve_layout(kle)
    config.update(keycodes=["KC_F12"], rgb=True)
    assert parse_layout(kle, config)["keys"][0]["keycode"] == "KC_F12"
    with pytest.raises(ValueError):
        parse_layout(kle, None)


def test_config_preview_without_cad(tmp_path, monkeypatch, capsys):
    kle = tmp_path / "layout.json"
    kle.write_text('[["Q", "Fn", "Enter"]]')
    argv = ["smilepcb", "infer-config", "--kle", str(kle), "--rgb"]
    monkeypatch.setattr(sys, "argv", argv)
    cli.main()
    output = capsys.readouterr()
    config = json.loads(output.out)
    assert config["keycodes"] == ["KC_Q", "KC_NO", "KC_ENT"]
    assert config["rgb"] is True
    assert "KC_NO" in output.err and "2" in output.err
    target = tmp_path / "keyboard.json"
    monkeypatch.setattr(sys, "argv", argv + ["--output", str(target)])
    cli.main()
    assert json.loads(target.read_text()) == config
    target.write_text("existing")
    with pytest.raises(SystemExit):
        cli.main()
    assert target.read_text() == "existing"


def test_unknown_name_and_quotes_do_not_enter_generated_config():
    _, config = resolve_layout(json.dumps([{'name': 'demo"\\x'}, ['A']]))
    assert config['name'] == 'SmilePCB 1'


def test_inference_rejects_ambiguous_rgb_selection():
    _, config = resolve_layout('[["A"]]')
    with pytest.raises(ValueError, match='config or --rgb'):
        resolve_layout('[["A"]]', config, rgb=True)
    with pytest.raises(ValueError, match='boolean'):
        resolve_layout('[["A"]]', rgb='false')


def test_preview_preserves_explicit_bytes_and_rejects_invalid_files(tmp_path):
    from smilepcb.stm32.generate import layout_inputs

    kle = tmp_path / 'layout.json'
    kle.write_text('[["Fn", "A"]]')
    config = tmp_path / 'keyboard.json'
    _, manual = resolve_layout(kle.read_text())
    manual['keycodes'][0] = 'KC_F1'
    config.write_text(json.dumps(manual, indent=4))
    layout, staged = layout_inputs(kle, config)
    assert staged['keyboard.json'] == config.read_bytes()
    assert layout['keys'][0]['keycode'] == 'KC_F1'
    config.write_text('null')
    with pytest.raises(ValueError, match='Configuration requires'):
        layout_inputs(kle, config)
    kle.write_bytes(b' ' * 65537)
    with pytest.raises(ValueError, match='bounded'):
        layout_inputs(kle)
