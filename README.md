# SmilePCB

[![Code: MIT](https://img.shields.io/badge/code-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/joxerx/smilepcb?include_prereleases)](https://github.com/joxerx/smilepcb/releases)

**Keyboard layouts → KiCad PCB projects and matching QMK firmware.**

SmilePCB automates placement, GPIO assignment, two-layer routing and native
checks for STM32F072CBT6 keyboards with a USB-C daughterboard connection,
MX hot-swap switches and optional SK6812MINI-E per-key RGB.

**[Play the interactive demo](https://joxerx.github.io/smilepcb/?play=1)** · [ANSI61 RGB](https://joxerx.github.io/smilepcb/?board=ansi61&play=1) · [Compact68 RGB](https://joxerx.github.io/smilepcb/?board=compact68&play=1)

[![Explore the routing replay with both copper layers visible](docs/images/routing-replay.png)](https://joxerx.github.io/smilepcb/?play=1)

**New in 2.0.0** · Add [`--auto-route`](docs/auto-route.md) to let SmilePCB
pick a router for your layout. On compatible RGB boards, it lays out repeated
rows and LED connections together and brings columns to the STM32 in parallel
groups. Rotated layouts and boards without RGB use the general router.

**Try it in the replay** · [Inspect the STM32 on Compact68](https://joxerx.github.io/smilepcb/?board=compact68&stage=2&layer=B&view=mcu).
Switch between **Rows + RGB** and **Fanout** to see where the column groups enter.
Both layers use front coordinates. The demo shows the KLE, three intermediate
states captured by replaying the routing plan, and the final checked board.
Every final track and via matched in the replay.

### Two builds from KLE

| Layout | 1.4.1 | 2.0.0 | Vias, old → new | Peak RSS, 2.0.0 | Copper |
| --- | ---: | ---: | ---: | ---: | --- |
| ANSI61 RGB | 5:14 | **1:22** | 394 → 194 | 1081 MiB | [Layers](docs/qualification/2.0.0-ansi61.png) · [STM32](docs/qualification/2.0.0-ansi61-stm32.png) |
| Compact68 RGB | 5:10 | **1:33** | 431 → 211 | 1291 MiB | [Layers](docs/qualification/2.0.0-compact68.png) · [STM32](docs/qualification/2.0.0-compact68-stm32.png) |

[Compare the STM32 bundles](docs/qualification/2.0.0-bundles.png) · [2.0.0 build data](docs/qualification/2.0.0.json) · [1.4.1 build data](docs/qualification/1.4.1.json)

Each time covers one full run through QMK. The KLE and config files match.
The circuit, GPIO assignment, routing options and machine load can differ.
The 2.0.0 runs used the default 20 mm USB limit. The earlier runs disabled
that limit. Sampled process RSS can miss short peaks.

Both two-layer builds passed independent KiCad checks on saved copies
with zero ERC or DRC findings, opens or schematic mismatches under the
[documented rules](docs/workflows/stm32.md#rule-scope). Hardware is untested.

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
Matrix and RGB traces can follow the angle of a
[rotated KLE cluster](docs/workflows/stm32.md#rotated-clusters). The router
reads the angle from the layout.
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
Use the automatic profile from the 2.0.0 examples.

```sh
smilepcb build --auto-route --kle ./layout.kle.json --config ./keyboard.json \
  --tools ./tools.json --controller-source ./sources/le-chiffre \
  --output ./build/keyboard
```

**Check the BOM before ordering.** The new engine uses its own STM32 circuit,
0402 passives and SOD-323 diodes. Keep the board, BOM and firmware from one
successful run together. To keep the general router, leave out `--auto-route`.
The [previous ordered profile](docs/workflows/stm32.md#general-router)
is still available.

The package includes ANSI61, Compact68 and ST40-derived inputs. Follow
[the input example](docs/workflows/stm32.md#inputs-and-run) to copy the files.
The ST40-derived 4x12 example is an input fixture. With RGB off, both
1.2.0 and 1.3.0 exhausted four placement attempts without finding room for
the controller in the tested configuration. Dense 40% hot-swap RGB builds
remain outside this qualification.

## Outputs and acceptance

Use a fresh output directory and keep the pinned controller source read-only.
Check for a successful exit and `complete: true` in `result.json`.
The project, schematics, BOM and QMK sources are in `finished/project/`.
For automatic builds, `selection.json` explains which engine ran.

- `spine-first` writes compiled firmware in `firmware/` and KiCad reports in `checks/`.
- `general` writes compiled firmware in `finished/firmware/`.
- Files in `rejected-spine/` are diagnostic only. Never use them for fabrication.

Review the keymap, parts, USB, power and physical fit before ordering or flashing.
See [automatic routing](docs/auto-route.md) for fallback and failure handling.

## CLI, MCP and development

`smilepcb-mcp` exposes the general router through serialized local jobs, with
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
