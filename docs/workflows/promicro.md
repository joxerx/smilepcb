# SparkFun Pro Micro RP2040

This experimental profile targets the [SparkFun Pro Micro RP2040](https://github.com/sparkfun/SparkFun_Pro_Micro-RP2040)
with 24 castellated lands. The module sits on the front of a single keyboard
PCB with its USB-C port facing the upper edge. The generator cuts a notch
under the connector. Leave space between the two switch banks for the
module. A conventional filled 60% layout usually lacks that space.

## Choose a circuit

| Layout | Without RGB | With `--rgb` |
| --- | --- | --- |
| Two angled banks | Direct GPIO, up to 18 row and column pins combined | 74HC138 selects columns |
| Aligned banks of 1u keys | Unsupported | 74HC138 selects rows |

The angled profile accepts up to 12 sense rows and 8 columns. To preserve
a matrix, label every key with a unique zero-based `row,column` pair.
Otherwise the generator assigns rows separately on each side of the module.
Columns run from the module outward. A half-row wider than eight keys uses
additional scan rows. Check the new scan coordinates and use matching firmware
when rebuilding older unlabeled layouts. Aligned banks require 3 to 8 rows and at most six
columns per side. The two sides share a PCB and ground plane. Split
keyboards connected by a cable and other Pro Micro variants are unsupported.

## Build

Install the [Python package](../../README.md#install), a C++17 compiler and
the [external tools](stm32.md#external-tools). Use the same trusted local
`tools.json` as for STM32. Its validator checks the complete toolchain,
including Java and the pinned JAR, even though routing here uses the
built-in engine. No donor PCB is needed. Use a fresh output directory.

```sh
smilepcb promicro --kle layout.kle.json --tools tools.json --rgb \
  --keycodes codes.json --output build/rgb

smilepcb promicro --kle layout.kle.json --tools tools.json \
  --keycodes codes.json --output build/direct
```

Supply one basic QMK keycode per key in serialized KLE order, for example
`["KC_A", "KC_B", "KC_C"]` for the first three entries. With ordinary legends
you can omit `--keycodes` to infer a US keymap. Coordinate labels carry no
typing assignment. Supply codes for those layouts and review any `KC_NO`
before flashing.

### Optional physical rows

The default preserves explicit KLE scan addresses. On two tilted banks with
a `row,column` label on every switch, add `--physical-rows` to move isolated
outer switches into the rows they line up with. The planner measures the
offset in each bank's local axes and looks for a common free scan column.
This can shorten row and LED connections at the cost of a longer column.
It works with both direct GPIO and RGB.

```sh
smilepcb promicro --kle layout.kle.json --tools tools.json --physical-rows \
  --rgb --keycodes codes.json --output build/physical-rgb
```

Review `project/matrix-map.json` for the original label, final matrix address
and keycode of each switch. The KLE geometry and keycode order stay fixed.
The PCB wiring and firmware can both change. Keep each build paired with
its own UF2. If the new rows would exceed the available outputs, omit the
flag to keep the original matrix.

## Angled column routing

The router tries to keep columns parallel below each bank of switches,
including the thumb keys. It can slide a shared turn past a ground via
without moving individual lanes out of the bundle. If the full bundle
cannot fit, the router uses the bottom edge instead. Check for
`column_contour_mm` in `selection.json` to see the selected contour offset
in millimeters. The field is absent for the bottom-edge route.

## Review the build

Open `project/keyboard.kicad_pro`. Check `project/BOM.csv`, the keymap in
`project/qmk/keymaps/default/keymap.c` and the matrix pins. The build checks
the schematic and saved PCB, including refilled zones, connectivity and
schematic parity. A failed check blocks QMK. Inspect `checks/`, `selection.json`
and `result.json`. Use only the corresponding board's `firmware/firmware.uf2`.

Direct scan uses the standard QMK ROW2COL scanner. The RGB configuration
uses a custom active-low [74HC138](https://www.ti.com/product/SN74HC138)
matrix scan, a switched LED supply and a separate data buffer. The firmware
starts with the LEDs off and limits brightness. Review the
[LED package and pin numbering](../compact-electrical.md) and check the
power budget before assembly.

The generated carrier uses two copper layers, hand-solder lands and no
paste apertures for the module. Check the actual module revision, bottom
clearances, connector access, mounting and case geometry. No physical
keyboard has been used to validate this profile. ERC and DRC do not
establish USB operation, power integrity or mechanical fit.

## Assembly side

RGB builds first place the 74HC138 decoder and its 100 nF capacitor on the
back, keeping the position and scan addresses of the module. A routing
conflict can restore the original top decoder. Use `--dual-smt` to request
that placement explicitly. The module itself is always hand-soldered on
the front. Direct scanning without RGB is unchanged.
