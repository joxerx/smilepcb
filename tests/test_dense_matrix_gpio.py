"""Reserve new outlets only when the regular banks are saturated."""

from smilepcb.keyboard_layout import COL_PINS, PROFILE, ROW_PINS, dense_matrix, matrix_gpio_pool


def model():
    pins = sorted(p for p in set(COL_PINS + ROW_PINS) if p.startswith(("A", "B")))
    return {
        "profile": PROFILE,
        "parts": [{"ref": "U_MCU", "value": "STM32F072CBT6", "no_connect": ["29", "30", "31"]}],
        "mcu_gpio_pads": {"A8": "29", "A9": "30", "A10": "31"},
        "layout": {"matrix_style": "ordered", "gpio": {"rows": pins[:6], "cols": pins[6:]}},
    }


def test_full_banks_can_use_three_spares_but_never_usb_swd_or_rgb():
    cfg = model()
    assert dense_matrix(cfg)
    assert matrix_gpio_pool(cfg) == set(COL_PINS + ROW_PINS) | {"A8", "A9", "A10"}
    cfg["parts"][0]["no_connect"].remove("30")
    cfg["mcu_gpio_pads"]["A10"] = "33"
    assert matrix_gpio_pool(cfg) == set(COL_PINS + ROW_PINS) | {"A8"}
    cfg["layout"]["gpio"]["rows"][0] = "A9"
    assert "A9" in matrix_gpio_pool(cfg)  # remains legal at final lane assignment


def test_unsaturated_banks_standard_layouts_and_other_parts_keep_the_original_pool():
    for key in ("smaller", "standard", "other", "package"):
        cfg = model()
        if key == "smaller":
            cfg["layout"]["gpio"]["cols"].pop()
        elif key == "standard":
            cfg["layout"]["matrix_style"] = "standard"
        elif key == "other":
            cfg["profile"] = "different"
        else:
            cfg["parts"][0]["value"] = "different"
        assert matrix_gpio_pool(cfg) == set(COL_PINS + ROW_PINS)
