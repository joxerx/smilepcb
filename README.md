# SmilePCB

[![Code: MIT](https://img.shields.io/badge/code-MIT-blue.svg)](LICENSE)
[![Release](https://img.shields.io/github/v/release/joxerx/smilepcb?include_prereleases)](https://github.com/joxerx/smilepcb/releases)

**[SmilePCB](https://smile.limited/) is an open-source keyboard PCB generator and autorouter.**

Start with a Keyboard Layout Editor (KLE) JSON file. By default SmilePCB places the STM32F072CBT6,
assigns GPIOs and routes a two-layer MX hot-swap keyboard with a USB-C daughterboard
connector. Add optional SK6812MINI-E per-key RGB with its power and control circuit.

The local build produces an editable KiCad schematic and PCB, a bill of materials
(BOM) and matching QMK firmware. On compatible RGB layouts the keyboard-specific
router plans rows and LEDs together and turns groups of column traces as a bundle.
See [three builds checked independently in KiCad](#three-rgb-builds-from-kle).

[Open Builder](https://smile.limited/builder/) · [Build your first board](https://smile.limited/guides/kle-to-kicad-and-qmk/) · [Compare routing tools](https://smile.limited/compare/)

**[Play the interactive demo](https://joxerx.github.io/smilepcb/?play=1)** · [ANSI61 RGB](https://joxerx.github.io/smilepcb/?board=ansi61&play=1) · [Compact68 RGB](https://joxerx.github.io/smilepcb/?board=compact68&play=1) · [ST40 grid RGB](https://joxerx.github.io/smilepcb/?board=st40&play=1)

[![Explore the routing replay with both copper layers visible](docs/images/routing-replay.png)](https://joxerx.github.io/smilepcb/?play=1)

**New in 2.4.0** · Compatible RGB layouts now try to put every machine-placed
part on the back. The board still uses two copper layers. The builder keeps
two-sided assembly where the parts or routes need it. Inspect the actual
[assembly split](docs/manufacturing.md) before choosing a factory service.

**New in 2.3.0** · [Open Builder](https://smile.limited/builder/) to edit your
layout, choose a controller and configure RGB and QMK. Download a project ZIP
and build it on an Apple Silicon Mac. Open the offline guide to review
Gerbers, drills, BOM, placement files and firmware before ordering a prototype.

**Updated in 2.2.1** · [Build a SparkFun Pro Micro RP2040 keyboard](docs/workflows/promicro.md)
with castellated pads and the module's own USB-C port. The experimental
`smilepcb promicro` command supports two switch banks with room at the top
for the module. Choose per-key RGB with a decoder, or direct GPIO scanning
on compatible angled layouts without RGB.
On angled boards, column bundles can follow the thumb keys. Use
`--physical-rows` to align eligible outer keys with their neighbors and
review any matrix changes in `project/matrix-map.json`.

**In 2.1.0** · On dense RGB grids the controller and connector can fit
between sockets inside the KLE outline. This path requires a C++17 compiler.
The [assembly guide](docs/compact-electrical.md) covers the revised STM32
supplies and RGB timing capacitor. Review older designs before ordering.

Add [`--auto-route`](docs/auto-route.md) to let SmilePCB
pick a router for your layout. [Rotated layouts](https://smile.limited/boards/ergonomic/)
and boards without RGB use the general router.

**Try the 2.1.0 replay** · [Inspect the STM32 between the ST40 sockets](https://joxerx.github.io/smilepcb/?board=st40&stage=2&layer=B&view=mcu).
Switch between **Rows + RGB** and **Fanout** to see where the column groups enter.
Both layers use front coordinates. The demo shows the KLE, three intermediate
states captured by replaying the routing plan, and the final checked board.
Every final track and via matched in the replay.

### Three RGB builds from KLE

| Layout | 2.0.0 | 2.1.0 | Vias in 2.1.0 | Longest straight triple | Copper |
| --- | ---: | ---: | ---: | ---: | --- |
| [ANSI61](https://smile.limited/boards/ansi61/) | 1:22 | 1:23 | 194 | 63.54 mm | [Layers](docs/qualification/2.1.0-ansi61.png) |
| [Compact68](https://smile.limited/boards/compact68/) | 1:33 | 1:43 | 211 | 63.63 mm | [Layers](docs/qualification/2.1.0-compact68.png) |
| [ST40 grid 4x12](https://smile.limited/boards/st40/) | No placement | 1:10 | 152 | 64.20 mm | [Layers](docs/qualification/2.1.0-st40.png) |

[STM32 close-ups](docs/qualification/2.1.0-bundles.png) · [2.1.0 build data](docs/qualification/2.1.0.json) · [2.0.0 build data](docs/qualification/2.0.0.json)

Each time covers one full run through QMK. Jobs overlapped and system load varied.
The same input files produced identical matrix track and via geometry on ANSI61
and Compact68 across versions. The last column of measurements shows the longest
straight segment shared by three parallel matrix nets. The ST40 grid used a
copy of the example with RGB enabled on both versions.

All three 2.1.0 boards passed independent KiCad checks on saved copies
with zero ERC or DRC findings, opens or schematic mismatches under the
[documented rules](docs/workflows/stm32.md#rule-scope). Hardware is untested.

## Install

**Apple Silicon Macs.** Choose **Build locally** in [Builder](https://smile.limited/builder/),
save the ZIP in Downloads, unzip it and double-click `Build.command`. You can
also copy the command on the **Run** step. Terminal runs the build. The local
progress page links to the order guide when verification passes.
See [one-command builds](docs/manufacturing.md#build-on-an-apple-silicon-mac)
for requirements, output files and troubleshooting.

### Manual CLI installation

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
Manual CLI builds need explicit tool paths, the pinned public donor directory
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
Use the automatic profile from the examples.

```sh
smilepcb build --auto-route --kle ./layout.kle.json --config ./keyboard.json \
  --tools ./tools.json --controller-source ./sources/le-chiffre \
  --output ./build/keyboard
```

**Check the BOM before ordering.** The built-in circuit uses SOD-323 diodes.
Passive footprints vary with placement. Keep the board, BOM and firmware from one
successful run together. To keep the general router, leave out `--auto-route`.
The [previous ordered profile](docs/workflows/stm32.md#general-router)
is still available.

The package includes ANSI61, Compact68 and ST40-derived inputs. Follow
[the input example](docs/workflows/stm32.md#inputs-and-run) to copy the files.
The ST40-derived example ships with RGB off. The RGB test uses the same
48 keys with lighting enabled in a copy. Check case and cable fit separately.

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

### Manufacturing package

To build a saved Builder project and export its prototype package in one
step, use the [local project workflow](docs/manufacturing.md#build-from-a-saved-project).
The project carries the layout, per-key RGB setting and QMK assignments.

After a successful STM32 or experimental Pro Micro build, export a prototype package locally. Use the same
KiCad 10 installation. Choose a new folder outside the build directory.

```sh
smilepcb package --build ./build/keyboard --output ./order/keyboard \
  --kicad-cli /path/to/kicad-cli --case
```

Open `order/keyboard/Guide.html` offline. The matching `order/keyboard.zip`
includes KiCad sources, fabrication plots and drills, assembly data, QMK firmware
and a part locator. The optional STM32-only `--case` exports an experimental layered case
with a rear USB-C mount for the C5-JSH daughterboard on compatible straight
MX boards. Review part numbers, orientations and fit
before ordering. See [production files and checks](docs/manufacturing.md).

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

## Acknowledgements

Special thanks to [ai03](https://ai03.com/),
[Noah Kiser](https://www.youtube.com/channel/UC45VUrCGJStbkWobT0FMTVA)
and the [Keyboard Atelier community](https://discord.gg/b7vwhHS)
for sharing their knowledge, inspiration and feedback.

Some great open-source PCBs worth checking out include
[Apollo87H](https://github.com/AcheronProject/Apollo87H),
[ice60v2](https://github.com/chillKB/ice60v2) and
[KeebsPCB](https://github.com/AcheronProject/KeebsPCB).

## License

Original code is MIT. Bundled CAD and layout-derived inputs retain their own
licenses; generated CAD is not automatically MIT. See
[third-party notices](THIRD_PARTY_NOTICES.md).
