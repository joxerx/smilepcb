# Installed STM32 KLE → PCB → QMK workflow

Use `smilepcb build` or the local MCP tool `generate_keyboard`. The
[ordered routing guide](../reference-style-routing.md) explains the matrix
and controller geometry. The [1.0.0 report](../qualification/1.0.0.json)
covers the ANSI61 and Compact68 RGB fixtures.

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

Provide complete KLE JSON plus a bounded `keyboard.json` sidecar. The schema has
`schema:1`, a name, profile `stm32f072-mx-mini-e-udb-c5`, one safe `KC_...` keycode
per serialized key and Boolean `rgb`. Supported geometry is unrotated, with
bounded MX key sizes; unsupported compound/rotated keys are rejected. The same
model derives matrix cells, physical terminals, final GPIOs, schematics and QMK.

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
smilepcb build --kle layout.kle.json --config keyboard.json --tools tools.json \
  --controller-source sources/le-chiffre --output build/keyboard \
  --matrix-style ordered --coherent-via-banks \
  --unified-controller-plan --component-corridors \
  --placement-attempts 4 --placement-budget-s 600 \
  --completion-budget-s 600 --routing-quality legacy \
  --process-profile fr4-2l-1oz-0p5-0p2 --usb-max-length-mm none
```

Use `compact68` or `st40-grid48` when copying the other examples. Keep the ST40
[SOURCES notice](../../smilepcb/stm32/inputs/st40-grid48/SOURCES.md) with redistributed
fixture inputs. ST40 selects 48 individual 1u positions, omits the optional
overlapping 2u position and disables RGB. The generated board uses SmilePCB
hardware. The example command above reproduces the RGB profile on ANSI61
and Compact68. The USB length cap is disabled for this profile. Omit
`--usb-max-length-mm none` for the default 20 mm limit.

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

The coordinator normalizes the pinned controller, chooses an orientation,
assigns GPIOs, checks USB and builds the matrix before adding RGB and power.
The example allows four placement attempts with a 600-second placement
budget each. Standard defaults allow eight attempts at 220 seconds each.
A failed attempt can reject a pose when a controller pin has no exit.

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
`finished/firmware/` and final bank evidence, when applied, in
`finished/bank-reflow/`. Failed runs retain diagnostics and `failure.json`.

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
