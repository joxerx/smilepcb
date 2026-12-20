# Installed STM32 KLE → PCB → QMK workflow

Use `smilepcb build` or the local MCP tool `generate_keyboard`. The
[ordered routing guide](../reference-style-routing.md) explains the matrix
and controller geometry. The [2.1.0 report](../qualification/2.1.0.json)
covers ANSI61, Compact68 and the ST40-derived 4x12 fixture with RGB.
The [assembly guide](../compact-electrical.md) describes the power changes.

## External tools

Use Python 3.11+, KiCad 10.0.7 on macOS arm64, Java 25, Freerouting 2.5.0, QMK CLI 1.1.8,
ARM GCC and `dfu-suffix`. Native support on other platforms is unqualified.
Tool provisioning is explicit; no native application, compiler or donor CAD is
bundled or downloaded automatically. The installed command accepts a tools JSON
with exactly these keys:

```json
{
  "kicad_app": "/path/to/KiCad.app",
  "java": "/path/to/java",
  "freerouting_jar": "/path/to/freerouting-2.5.0.jar",
  "qmk_home": "/path/to/qmk_firmware",
  "qmk_bin": "/path/to/qmk",
  "arm_gcc": "/path/to/arm-none-eabi-gcc",
  "compiler_libraries": [],
  "dfu_suffix": "/path/to/dfu-suffix"
}
```

Paths resolve relative to that JSON. `compiler_libraries` may be empty.
The package resource `smilepcb.stm32/tools.example.json` supplies the same template.
The Freerouting JAR SHA256 is enforced:

```text
f6f51bb02245e8e717f9359bd260cc9c5c0b1bc0acc8b7cb2cd5b8ffeb5de3c7
```

Provision [KiCad](https://www.kicad.org/download/),
[Freerouting 2.5.0](https://github.com/freerouting/freerouting/releases/tag/v2.5.0)
and [QMK](https://docs.qmk.fm/newbs_getting_started) separately. The recorded QMK
source is `98e65cf3e1fb4bf61367d469a62d3cce0a9fac20`; initialize its pinned
submodules. Firmware receipts fingerprint the actual runtime files. A Git-less
runtime copy reports `runtime_commit_verified: false`; that does not independently
verify its upstream revision.

## Explicit public controller source

Select a working directory outside the installation. Fetch the pinned public
Le Chiffre source yourself, and copy its four required files into a dedicated
source directory. For example, from your working directory:

```sh
mkdir -p sources/le-chiffre
git clone https://github.com/sporkus/le_chiffre_keyboard_stm32.git upstream-le-chiffre
git -C upstream-le-chiffre checkout --detach 57f64495c4b6dca1566b8ddbd464849c4023a56f
cp upstream-le-chiffre/kicad/pcb/stm32_hotswap_chiffre.kicad_pcb sources/le-chiffre/
cp upstream-le-chiffre/COPYING upstream-le-chiffre/readme.md sources/le-chiffre/
python - <<'PY'
from importlib.resources import files
from pathlib import Path
Path('sources/le-chiffre/manifest.json').write_bytes(
    (files('smilepcb.stm32') / 'controller-manifest.json').read_bytes())
PY
```

The PCB SHA256 is
`984473f03db99eda31c3b5f12a3bb2e3d07199ed8e2577d0f6cd78b123639b82`.
The manifest, README and COPYING are checked too. Symlinked donor files and
mismatched sources fail before generation. The original source is read-only;
verified copies/provenance and the donor's CERN-OHL-W-2.0 license accompany the
new generated project. This is not permission to substitute private hardware.

## Inputs and run

Use a complete, strict KLE JSON array from KLE or KLE-ng. A raw editor
fragment, a VIA definition or a QMK keymap is a different format. The parser
accepts up to 128 keys within 32u by 10u, subject to the available GPIOs.
Supported widths are 1, 1.25, 1.5, 1.75, 2, 2.25, 2.75, 3 and 6.25u.
Tall keys must be 1u by 2u. The STM32 workflow accepts
[rotated clusters](#rotated-clusters). Compound keys such as ISO Enter
and overlapping layout options are rejected.

Omit `--config` to generate a starter
`keyboard.json` from the legends. RGB defaults to off. Use `--rgb` to enable it.
Preview the JSON on stdout or save a new file to edit.

```sh
smilepcb infer-config --kle layout.kle.json
smilepcb infer-config --kle layout.kle.json --rgb --output keyboard.json
```

Inference targets a single US QMK layer. It recognizes common labels,
shifted US symbol pairs, a blank 6.25u spacebar, left and right modifiers by
position and a conventional numeric keypad anchored by Num Lock. It cannot
reconstruct Fn behavior, macros, custom layers or regional keymaps.
Unknown or ambiguous legends keep their physical switch and default to
`KC_NO`. Review the one-based key positions printed on stderr before flashing.
The order is the order of the key strings in the KLE file.

The build saves the resolved file as `inputs/keyboard.json` and hashes it
alongside the original KLE. For automatic builds, `result.json` includes
`inferred_config.disabled_key_ids`. Edit a copy and use `--config` for
a repeatable build. An explicit config supplies both lighting and keycodes
and cannot be combined with `--rgb`. It must contain `schema` set to 1,
a `name`, the `profile` value `stm32f072-mx-mini-e-udb-c5`, a `keycodes`
array with one safe `KC_...` identifier per key and a Boolean `rgb`. This
explicit mode also works with 1.1.0. Both modes use the same matrix,
placement, routing and verification pipeline.

Installed package resources include three example input directories. To copy a
fixture into your working directory without needing a checkout:

```sh
python - <<'PY'
from importlib.resources import files
from pathlib import Path
source = files('smilepcb.stm32') / 'inputs' / 'ansi61'
for name in ('layout.kle.json', 'keyboard.json'):
    Path(name).write_bytes((source / name).read_bytes())
PY
smilepcb build --auto-route --kle layout.kle.json --config keyboard.json \
  --tools tools.json --controller-source sources/le-chiffre --output build/keyboard
```

Use `compact68` or `st40-grid48` when copying the other examples. Keep the ST40
[SOURCES notice](../../smilepcb/stm32/inputs/st40-grid48/SOURCES.md) with redistributed
fixture inputs. ST40 selects 48 individual 1u positions, omits the optional
overlapping 2u position and disables RGB. The generated board uses SmilePCB
hardware. All three RGB trials used `--auto-route` and the default 20 mm USB limit.

To reproduce the dense example, use the same tools and controller source
as above. Install a C++17 compiler as `c++` on PATH. Start in a fresh directory
and review the three disabled keycodes before flashing. This run uses the normal
KLE outline. Only use `--inset-frame` with a separate mechanical drawing.

```sh
python - <<'PY'
from importlib.resources import files
from pathlib import Path
import json
src = files('smilepcb.stm32') / 'inputs' / 'st40-grid48'
Path('layout.kle.json').write_bytes((src / 'layout.kle.json').read_bytes())
cfg = json.loads((src / 'keyboard.json').read_text())
cfg['rgb'] = True
Path('keyboard.json').write_text(json.dumps(cfg, indent=2) + '\n')
PY
smilepcb build --auto-route --kle layout.kle.json --config keyboard.json \
  --tools tools.json --controller-source sources/le-chiffre --output build/grid48
```

### Automatic routing

The CLI can try an integrated STM32 circuit on regular RGB layouts.
It routes the rows, LEDs and their supply rails together, groups the
column fanout, connects USB, then finishes controller support and ground.
The [selection guide](../auto-route.md) covers fallback to the general router.

Read `selection.json` and require `complete: true` in `result.json` after a
successful exit. The `spine-first` engine writes the PCB, BOM and QMK sources
under `finished/project/`, compiled firmware under `firmware/` and KiCad reports
under `checks/`. The `general` engine uses the output paths below. Keep all
manufacturing files and firmware from the same run.

### General router

Use this explicit 1.4.1 profile to reproduce the earlier routing options.

```sh
smilepcb build --kle layout.kle.json --config keyboard.json --tools tools.json \
  --controller-source sources/le-chiffre --output build/keyboard \
  --matrix-style ordered --coherent-via-banks \
  --unified-controller-plan --component-corridors \
  --placement-attempts 4 --placement-budget-s 600 \
  --completion-budget-s 600 --routing-quality legacy \
  --process-profile fr4-2l-1oz-0p5-0p2 --usb-max-length-mm none \
  --field-first --retain-field --search-lookahead --trial-fill --fast-finish
```

This command disables the USB length cap. Omit `--usb-max-length-mm none`
to keep the 20 mm default. Both modes check pair geometry and skew.

### Rotated clusters

Since 1.4.0, `smilepcb infer-config` and `smilepcb build` accept KLE rotation
properties in the first object of a row. Positive `r` turns clockwise in
degrees. `rx` and `ry` locate the rotation center in key units. Later rows
inherit the angle and origin until changed. An origin change resets the
cursor before the row offsets apply.

Try this small input with `smilepcb infer-config --kle tilt.json --rgb`
to inspect the key assignments. It illustrates the syntax only.

```json
[[{"r":7,"rx":3,"ry":1},"A","B"],["C","D"]]
```

For rotated layouts the generator groups top edges into one-key bands
before rotation, then orders each electrical row by physical X. Multiple
KLE rows can therefore describe one electrical row. Labels such as `0,2`
do not assign matrix coordinates. Check the inferred keycodes and replace
`KC_NO` entries in `keyboard.json` before using the firmware.

In 1.4.1, the router uses the local axes of rotated key groups to plan
matrix lanes and per-key RGB connections. For example, on a board with
two angled halves, a long row can follow each half at its own angle.
The finishing pass can move a bend so nearby RGB and matrix traces run
parallel while keeping their endpoints fixed. Short connections at pads,
obstacles and transitions between clusters can still follow the board
axes. Review both layers in KiCad.

The full rotated outline of each key must fit the board envelope. The
workflow builds a single rectangular board with one controller. Key
spacing, room for the controller and available GPIOs still limit routing.
For tight staggered layouts, try the ordered command above without
`--field-first`, `--retain-field` and `--search-lookahead` to place the
controller before routing the key field.

### Faster ordered builds in 1.3.0

The explicit 1.4.1 command enables five CLI options. Omit all five to use the
previous command. The first three require ordered routing, component
corridors and a unified controller plan.

- `--field-first` drafts the switch field before choosing the first STM32
  placement. The draft helps rank the side and rotation of the controller.
- `--retain-field` rechecks drafted groups against the placed components and
  USB path. The router can keep compatible groups and rebuild blocked ones.
  This option implies `--field-first`.
- `--search-lookahead` probes exits, budgets early signal and matrix searches
  by state count, and can move on when a pose stalls and alternatives remain.
  It also implies `--field-first`. A separate connectivity check determines
  whether a finer pass can be skipped. Time limits still apply.
- `--trial-fill` tests ground fill on a copy when a final RGB supply
  connection is missing. The router checks connectivity before accepting it.
- `--fast-finish` overlaps cleanup on a copy with intermediate checks.

The `--fast-finish` flag batches endpoint cleanup, optional bank
reflow and corner alignment on a separate project copy. It queries KiCad
connectivity for dangling ends and preserves the pad partitions after each
cleanup. The saved candidate must pass the independent board checks, ERC and
DRC before it replaces the original. If the candidate is rejected, the normal
finishing path runs with the remaining time. The default is unchanged.
`finished/fast-result.json` records the attempt and any fallback reason.

### Output and fabrication settings

Output must be new and outside the installation/controller-source directory.
All projects, intermediate attempts, checks, firmware, native configuration and
cache files remain below it. The command is independent of repository location
and current working directory. Existing source recipe commands are compatibility
shims to these package-owned stages; they contain no second routing engine.

The tested process uses 0.15 mm minimum trace width and clearance, 0.2 mm
edge clearance and 0.5/0.2 mm vias with 0.15 mm radial annulus. Check those
assumptions with your fabricator. `legacy-0p6-0p3` remains available as a
different process profile. The default routing cost is `turns`. Selecting
`legacy` changes the path cost while retaining physical checks.

## Routing and acceptance

The general router normalizes the pinned controller, chooses an orientation,
assigns GPIOs, checks USB and builds the matrix before adding RGB and power.
The explicit 1.4.1 example allows four placement attempts with a 600-second placement
budget each. Standard defaults allow eight attempts at 220 seconds each.
A failed attempt can reject a pose when a controller pin has no exit.

Placement and routing use elapsed time. Individual steps, including the
field draft and USB search, can time out before the overall placement
budget expires. If a previously working layout reports a timeout, retry
one build at a time in a foreground terminal with the same options and
a fresh output directory. Review the placement attempts in the build
output before changing geometry or pin assignments.

Every numbered matrix terminal and MCU alias is mandatory. Cleanup and native
connectivity precede the fixed receipt. Composition can rebind only declared
schematic paths and exported net labels; recorded copper/terminal geometry is
fixed and checked again. RGB, power, ground and bounded recovery consume that
same contract. A matrix-only result is not a finished board.

The final gate requires native ERC, DRC, schematic parity, zero unconnected
items, independent pad connectivity, two copper layers and clean matching
QMK. For ordered coherent banks the optional last pass works on a copy
of that checked project. It can replace generated controller accesses,
move local returns and reconnect eligible test signals. The new handoff
and saved copper must pass verification again. A rejected candidate keeps
the previous project. Inspect `bank_reflow` in the top-level `result.json`.

A successful run records `complete: true` and `fresh_from_kle: true`.
Find the accepted board in `finished/project/`, firmware in
`finished/firmware/` and the fast path receipt in
`finished/fast-result.json` when that path runs. The separate bank pass writes
its evidence to `finished/bank-reflow/`. Failed runs retain diagnostics and `failure.json`.

The completion budget covers the final stages only. Freerouting runs with
a 512 MiB heap and two CPUs. QMK uses two compiler jobs. Native processes
require additional memory. Search results can vary with available time.

## Rule scope

KiCad checks use `--severity-all` and schematic parity. Accepted projects have
empty DRC exclusion lists. The explicit profile retains these five ignored
categories: `footprint_filters_mismatch`, `footprint_type_mismatch`,
`missing_courtyard`, `track_not_centered_on_via` and
`tuning_profile_track_geometries`. Zero findings refers to this documented
profile, not all possible categories being enabled. No tolerance or exception is
added to improve the release result.
