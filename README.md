# SmilePCB

[![Code: MIT](https://img.shields.io/badge/code-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/joxerx/smilepcb?include_prereleases)](https://github.com/joxerx/smilepcb/releases)

**Keyboard layouts → KiCad PCB projects and matching QMK firmware.**

SmilePCB automates placement, GPIO assignment, two-layer routing and native
checks for STM32F072CBT6 keyboards with a USB-C daughterboard connection,
MX hot-swap switches and optional SK6812MINI-E per-key RGB.

**[Play the interactive demo](https://joxerx.github.io/smilepcb/?play=1)** · [ANSI61 RGB](https://joxerx.github.io/smilepcb/?board=ansi61&play=1) · [Compact68 RGB](https://joxerx.github.io/smilepcb/?board=compact68&play=1)

[![Explore the routing replay with both copper layers visible](docs/images/routing-replay.png)](https://joxerx.github.io/smilepcb/?play=1)

Step through a KLE layout and four saved PCB states from each 1.4.0 build.
Switch layers, isolate a trace group or zoom in on the STM32. The animation
reveals changes between saved states. It runs in your browser without
installing KiCad or starting a new build.

**Try this** · [Zoom in on the Compact68 controller](https://joxerx.github.io/smilepcb/?stage=3&layer=B&view=mcu).
Toggle **RGB** and **Fanout** to inspect the column traces on the right.
Both layers use front coordinates. Colors identify signal groups.

The **ordered matrix** profile groups adjacent STM32 column pins into parallel
lanes. You can route the key field before choosing the controller
position and reuse connections that clear the final components.
The [example command](#build-from-kle) enables these options.
The standard profile remains the default. See the [routing guide](docs/reference-style-routing.md).

[Compare the STM32 bundles side by side](docs/qualification/1.4.0-bundles.png)

### Two builds from KLE

The [qualification report](docs/qualification/1.4.0.json) records the inputs,
options and full build times through QMK. Both two-layer projects passed
independent KiCad checks with zero ERC findings, DRC findings, open connections,
warnings and schematic mismatches under the
[documented rule scope](docs/workflows/stm32.md#rule-scope).

| Layout | 1.3.0 | 1.4.0 | Peak RSS (1.4.0) | Vias | Grouped length | Copper |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| ANSI61 RGB | 5:19 | **5:30** | 1378 MiB | 394 | 55.3% | [Layers](docs/qualification/1.4.0-ansi61.png) · [STM32](docs/qualification/1.4.0-ansi61-stm32.png) |
| Compact68 RGB | 5:09 | **5:07** | 1694 MiB | 431 | 53.6% | [Layers](docs/qualification/1.4.0-compact68.png) · [STM32](docs/qualification/1.4.0-compact68-stm32.png) |

Each time covers one completed run. Earlier attempts hit timeouts in
resource monitoring or placement and are excluded. The 1.4.0 builds shared a machine with
other jobs. The 1.3.0 builds ran one at a time with the same CLI options.
These timings are indicative only.
The process-tree RSS samples can miss peaks shorter than one second.
Time limits may change which placement finishes first.

Grouped length counts matrix traces within 30 mm of their STM32 pads along
the copper that run together in groups of at least three. It covers both
layers and all four sides. The report lists pitch and overlap thresholds.
Hardware operation has not been verified.

## Install

Python 3.11+ is required. Install the wheel from the
[Releases page](https://github.com/joxerx/smilepcb/releases), or install source:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

The package contains the complete coordinator, stage workers and fixture inputs.
Native tools and donor CAD are installed separately. The tested toolchain is
macOS arm64, KiCad 10.0.7, Java 25, Freerouting 2.5.0 and pinned QMK/ARM tools.
Follow the [STM32 setup guide](docs/workflows/stm32.md).

## Build from KLE

Export a complete KLE JSON array from KLE or KLE-ng. SmilePCB accepts
rectangular MX keys in the [supported sizes](docs/workflows/stm32.md#inputs-and-run).
**New in 1.4.0** · Use [rotated KLE clusters](docs/workflows/stm32.md#rotated-clusters)
for angled key groups and staggered columns on one STM32 board. Existing
layouts keep their build commands and defaults.
The build still needs explicit tool paths, the pinned public donor directory
and a new output directory.

Omit `--config` to infer one US QMK layer
from the legends. Add `--rgb` for per-key lighting. Preview the assignments
without KiCad or QMK before starting a build.

```sh
smilepcb infer-config --kle ./layout.kle.json --rgb --output ./keyboard.json
```

Check any keys reported as `KC_NO`. They are disabled until you assign a code.
Pass the edited file with `--config`, or replace `--config ./keyboard.json`
with `--rgb` in the command below to use the inferred keymap directly.
Version 1.1.0 requires the explicit file.

Run the ordered profile used for qualification with the following options.

```sh
smilepcb build --kle ./layout.kle.json --config ./keyboard.json \
  --tools ./tools.json --controller-source ./sources/le-chiffre \
  --output ./build/keyboard \
  --matrix-style ordered --coherent-via-banks \
  --unified-controller-plan --component-corridors \
  --placement-attempts 4 --placement-budget-s 600 \
  --completion-budget-s 600 --routing-quality legacy \
  --process-profile fr4-2l-1oz-0p5-0p2 --usb-max-length-mm none \
  --field-first --retain-field --search-lookahead --trial-fill --fast-finish
```

`none` disables only the geometric USB length cap. It preserves clearance,
connectivity, pair-skew and the current single-layer/no-via USB checks. Impedance and signal integrity require separate review. The ordinary default remains 20 mm.
The 600-second budgets apply to individual stages. For the routing method
above use the entire command, including `--routing-quality legacy`. This cost
setting is independent of the ordered geometry. Standard mode uses
`--matrix-style standard` and keeps the existing defaults.

The package includes ANSI61, Compact68 and ST40-derived inputs. Follow
[the input example](docs/workflows/stm32.md#inputs-and-run) to copy the files.
The ST40-derived 4x12 example is an input fixture. With RGB off, both
1.2.0 and 1.3.0 exhausted four placement attempts without finding room for
the controller in the tested configuration. Dense 40% hot-swap RGB builds
remain outside this qualification.

## Outputs and acceptance

A successful build retains a KiCad PCB and schematics, BOM, QMK sources and a
clean firmware build, plus native and independent verification receipts under
`finished/`. All generated files and scratch data stay below the chosen output.
Choose a new output directory. The controller source is read-only and checksum-pinned.
Look for `bank_reflow.accepted` and `corner_cleanup.accepted` in
`result.json` to see which optional passes were applied. A rejected candidate keeps the checked original
board and records a reason.

Acceptance requires the complete matrix, ERC/DRC and schematic parity,
independent saved-board pad connectivity, matching GPIO/key/LED positions and
clean QMK. DRC zero refers to the documented
[five-category rule profile](docs/workflows/stm32.md#rule-scope).
Failed builds retain diagnostics and do not produce an accepted result.

## CLI, MCP and development

`smilepcb-mcp` exposes the same generator through serialized local jobs, with
explicit workspace boundaries and cancellation cleanup. Existing inspect,
preview and encoder operations retain their bounded synthetic profiles.
See [CLI/MCP usage](docs/workflows/cli-mcp.md).

```sh
python -m pip install -e '.[test]' build
python -m pytest -q
python -m build
```

CI checks portable tests, built artifacts and installed entry points outside
the checkout. Native checks require separately selected KiCad/QMK tools.

- [Community and component sources](docs/sources.md)
- [Contributing and issue/PR guidance](CONTRIBUTING.md)
- [Changelog](CHANGELOG.md), [security policy](SECURITY.md)

Original code is MIT. Bundled CAD and layout-derived inputs retain their own
licenses; generated CAD is not automatically MIT. See
[third-party notices](THIRD_PARTY_NOTICES.md).
