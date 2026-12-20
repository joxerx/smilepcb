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
For example, the new ANSI61 and Compact68 builds use 1N4148WS diodes
in SOD-323, 0402 passives and a 4.7 uF C_BULK. Review the BOM and power
design before ordering. Use the parts, PCB and firmware from the same run.

For a compatible RGB layout, replace `--auto-route --controller-source "$DONOR"`
with `--spine-first` to require the built-in circuit. This mode stops if it
cannot route the board. It does not require the external controller source.

Angled groups, no RGB, unsupported rank geometry, missing controller space
or an incompatible process or quality profile go to the general engine.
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
