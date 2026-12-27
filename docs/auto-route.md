# Automatic routing for STM32 keyboards

Use the [pinned controller source](workflows/stm32.md#explicit-public-controller-source)
for fallback. Set `DONOR` to that directory. Start with a new output directory.

```sh
smilepcb build --auto-route --controller-source "$DONOR" \
  --kle layout.kle.json --config keyboard.json --tools tools.json --output new-board
```

For an inferred keymap use `--rgb` instead of `--config keyboard.json`.
Review the keycodes before flashing. The inferred keymap may contain disabled positions.

The selector is opt-in. The existing `--controller-source` flow and explicit
`--spine-first` flow remain available. Automatic routing uses the ordered
matrix style. Use explicit mode to tune the individual planning switches.

For a regular RGB field the selector tries the paired trunks with the built-in
STM32 circuit. It uses a different component layout, BOM and GPIO map from
the general engine. The general engine uses the supplied controller source.
The built-in circuit uses 1N4148WS diodes in SOD-323. VDD and VDDIO2
each have a 4.7 uF reservoir. VDDA uses 10 nF and 1 uF. Inset boards
use 0603 for both 4.7 uF parts. Check the [assembly guide](compact-electrical.md)
and BOM for the selected path. Keep the PCB and firmware from the same run.
The general engine keeps the imported core's local capacitors. When the
bank reservation is active, support parts use supply pin positions to
guide placement while preserving the escape paths.

### Assembly side

Regular STM32 RGB boards try a bottom-only SMT placement first. The planner
reserves the right column bank, switch sockets and stabilizers before placing
the buffer and load switch. If clearance or routing fails, it retries the
original population on the same matrix plan. An inset or general design uses
its existing component layout. A failed tool, ERC, parity check or firmware
build stops the process.

Read `smt_selection` in `result.json` for the selected placement and reason.
For an exported build, `Order/manifest.json` records the actual SMT count on
each side under `assembly.sides`. Top test pads do not need solder paste.
Use `--dual-smt` to select the original placement. To require a bottom-only
result, use `--spine-first --bottom-smt` with an RGB configuration.

For a compatible RGB layout, replace `--auto-route --controller-source "$DONOR"`
with `--spine-first` to require the built-in circuit. This mode stops if it
cannot route the board. It does not require the external controller source.

When the usual controller bay is missing, automatic routing can fit the
STM32 between two sockets and the daughterboard connector between the
sockets directly below. This keeps the normal KLE outline and uses both
copper layers. The planner selects the gap from the available GPIO banks,
bottom key widths and regular MX pitch. It accepts three or four complete
level rows of 1u keys and allows horizontal 2u keys in the last row. The
last row must leave a pair of adjacent 1u keys within reach of both banks.
This path requires a C++17 compiler named `c++` on PATH. The build compiles
the bundled local router in its own output directory. Successful builds
record `"placement": "inset"` in `selection.json`.

A KLE input describes switch positions, not case geometry. For an explicit
mechanical outline on this path, supply `--inset-frame frame.json`. Its
`grid` is the sorted list of switch centre pairs in mm relative to the
top-left switch. Each entry in `cuts` is a line (two points) or an arc
(start, midpoint, end) in the same coordinates. This option is intended for
tight regular frames. It refuses to fall back to another outline. Check
connector access, switch bodies, component heights and case clearance on
the actual hardware.

Angled groups, no RGB, unsupported geometry, no suitable bay or inset gap,
a missing inset compiler or an incompatible process or quality profile
go to the general engine when no frame was specified.
For angled groups automatic routing defaults to the legacy cost profile
(no added penalty per bend). An explicit `--routing-quality turns` takes
precedence. This cost setting leaves USB, clearance and acceptance checks intact.

If the paired trunks cannot clear obstacles, leave disconnected pads or
fail board DRC, the general engine gets one fresh attempt from the saved
inputs. Its placement and completion budgets apply separately. No routing
is imported from the rejected board. Tool errors, USB policy failures,
ERC, schematic parity problems and firmware failures stop the build.

Check `selection.json` for the chosen engine and reason. A late rejected
attempt is retained in `rejected-spine/` for diagnosis only. Require a
successful exit and `result.json` with `complete: true` before using
`finished/project/`. Both engines must pass their regular KiCad checks
and build QMK. Physical fit and electrical performance need separate checks.
