# From a completed build to a prototype

## Build on an Apple Silicon Mac

1. In Builder choose **Build locally**. Select the onboard STM32 or an
   experimental SparkFun Pro Micro RP2040. Review any disabled keys and the
   optional case or row mapping settings.
2. Choose **Continue**. **View run command** shows the command before you
   download. **Back** keeps the same filename until you change a setting.
   Choose **Download ZIP** and unzip it in **Downloads**. Safari may already
   have done this for you.
3. Double-click **Build.command** in the project folder to run it in Terminal.
   You can also use **Copy command** in Builder and paste the short command
   into Terminal. Keep the original folder name for that option. If you
   prefer to start from the ZIP, choose **Run directly from ZIP**.
   Only run projects you trust. macOS may restrict downloaded scripts.
   If macOS prompts you to install Apple Command Line Tools, confirm the
   system dialog. Keep Terminal open until the build finishes.
4. Follow each stage in Terminal or in the local `Progress.html` that opens
   in your browser. If it doesn't open, find it under `Results` in the new run
   folder. You can close the page without stopping the build. The download bar measures bytes. Stages without a known total show
   a moving bar and elapsed time. A check marks each completed stage.
5. After verification choose **Open order guide** or open `Order/Guide.html`. The order files are also bundled as `Order.zip`.
   Read the guide before uploading individual fabrication and assembly files.
   Firmware is a BIN for STM32 or a UF2 for RP2040. This step does not flash a
   device, upload your design or submit an order.

Allow 5 GB of free space plus any space required for Apple's tools. The first
build fetches up to 1.9 GB from the tool and component publishers. Subsequent
runs reuse the installed Python, compiler, Make and QMK tools under
`~/Library/Caches/SmilePCB/installed`. The two controllers share that
installation. STM32-specific tools have a separate cache entry. The launcher
checks file hashes, modes and symlinks before reuse. A changed or incomplete
entry is rebuilt from verified archives in `~/Library/Caches/SmilePCB/downloads`.
It verifies and mounts the KiCad image read-only each time. All generated
boards, configurations, QMK targets and compilation outputs remain isolated.
You can clear the SmilePCB cache between runs at the cost of a new download.
The launcher handles setup without Homebrew, a separate Python installation,
a toolchain configuration or a QMK checkout.
The module build skips Java, Freerouting, the donor files and dfu-suffix.

If you moved the expanded project, run `bash Build.command` from inside it.
For older downloads that contain `build.sh`, use `bash build.sh` instead.
After a network interruption, run the same launcher again. A fresh result
directory preserves earlier runs.
A successful run writes `build.json` with tool hashes, the project and order
hashes, cache hits and timings. The `engine_s` and `export_checks` durations
are included in `timing_s.build_and_export_s`. A failed build can leave a Diagnostics folder.
Inspect the board, footprint orientations, disabled keys and parts availability
before sending a prototype for manufacture.

## Build from a saved project

For the manual CLI workflow, select **Use an existing SmilePCB CLI** and
download the JSON file. Set up the
[STM32 tools and controller source](workflows/stm32.md) first. Run this from
your local working directory with SmilePCB 2.3.0.

```sh
smilepcb build --auto-route --project ./ANSI61.smilepcb.json \
  --tools ./tools.json --controller-source ./sources/le-chiffre \
  --output ./build/ANSI61 --package ./order/ANSI61 --case
```

The version 1 project contains the KLE source, name, controller, RGB setting and QMK
assignments. Review any `KC_NO` keys before building. Use `--project` on
its own instead of supplying `--kle`, `--config` or `--rgb`. The build and
export run on your computer. Omit `--case` to skip mechanical files. If
export fails after a successful build, reuse that build below.

## SparkFun Pro Micro RP2040

For a compatible two-bank layout select the experimental module in Builder.
Use the [Pro Micro toolchain](workflows/promicro.md) and the same SmilePCB release.

```sh
smilepcb promicro --project ./keyboard-rp2040.smilepcb.json \
  --tools ./tools.json --output ./build/keyboard-rp2040 \
  --package ./order/keyboard-rp2040
```

The project carries the RGB setting and QMK keycodes. With explicit matrix
labels on tilted banks you can opt into `--physical-rows` in the command.
Review the resulting `KiCad/matrix-map.json`. The canvas shows STM32 estimates.
The local solver checks placement of the actual module. The module is hand
soldered, uses its own USB-C and gets a UF2 image. Case export requires STM32.
Old controller-neutral project files still work with either build command.
Pro Micro runs predating the export receipt require a fresh build.

## Export a completed build

Use a local build you trust. Keep the whole directory produced by
the chosen build command including `result.json`. Point
`--build` at that directory. A PCB file alone cannot identify its firmware.
This exporter reuses the saved routing and binary. It does not reroute,
compile, send data to a factory or place an order.

```sh
smilepcb package --build ./build/keyboard --output ./order/keyboard --case
```

The CLI looks for `SMILEPCB_KICAD_CLI` or `kicad-cli` on PATH. Pass
`--kicad-cli /path/to/kicad-cli` to select an installation explicitly.
Use KiCad 10 with its matching symbol and footprint libraries.
On macOS the exporter loads those tables in a temporary configuration.
Use distinct paths for the original build and the new package. Both the
directory and its sibling ZIP must be new.

## What to open

Extract the entire ZIP and open `Guide.html` in a browser. The guide works
offline. Select a reference to see its origin, side and first pad where
available. The bottom view mirrors left to right. Component markers only
locate parts. Use KiCad to inspect exact pad geometry and orientation.

| File | Purpose |
| --- | --- |
| `Manufacturing/Gerber.zip` | Upload for bare PCB quoting. Seven X2 layers with separate PTH and NPTH metric Excellon drills. |
| `Manufacturing/BOM.csv` and `CPL.csv` | Matching SMT population for both sides. Nominal values, footprint names and uncorrected KiCad origins. |
| `Manufacturing/Stencil.zip` | Top and bottom paste for the SMT list. Generated on a temporary plot copy with manual parts excluded. |
| `Manufacturing/Manual.csv` | Hot-swap sockets, stabilizers and castellated module where fitted. The switch stem is offset from the socket pickup point. |
| `Manufacturing/Extras.csv` | Shopping checklist for manual components, switches, caps, USB daughterboard, harness and optional case hardware. |
| `KiCad/` | Original PCB, schematics, libraries, nominal BOM, KLE, config and matching QMK sources. |
| `Firmware/` | Matching compiled binary and layout-indexed key test list. |
| `Reports/` | Fresh ERC and DRC reports, DRC after refill and the original KiCad position export for review. |
| `manifest.json` and `SHA256SUMS` | Summary and file hashes. Check with `shasum -a 256 -c SHA256SUMS` from the package root. |

The full ZIP contains firmware and design data. Only submit the specific files
required by the service. Coordinates in the placement file use the same
absolute origin as Gerbers, Y up, in mm. Positive rotations are counterclockwise
in the native KiCad convention, normalized to the range [0,360). Verify the
assembler's interpretation, pickup offsets, pin 1, LED variant, component
ratings and substitutions before ordering. Supplier part numbers are left
open. See [electrical review and bench tests](compact-electrical.md).

## Checks and boundaries

Both STM32F072 and the experimental SparkFun RP2040 carrier support export.
Every switch and diode is checked against QMK matrix coordinates and scan direction.
The offline guide distinguishes LED pinouts, diode polarity and firmware formats.
A clean result can still have disabled keys. Review every KC_NO in the guide.
KLE geometry alone does not reproduce another board's outline or mounting holes.

The exporter requires a completed receipt with matching
board, inputs, QMK sources and binary. It rejects mismatches between PCB,
source BOM, KiCad positions and plotted paste references. It checks every
drill hit against pads and vias, including position, diameter and plating.
In a combined build and export, the exporter can reuse the current process's
clean native ERC and as-saved DRC including all track errors and schematic
parity. The PCB, schematics, rules, project libraries, resolved tables and
KiCad executable must match the fingerprints taken before and after the
checks. No external reports are accepted. Standalone exports and cache
misses run both checks again. Every export runs a fresh DRC with temporary
zone refill on the final copy. An error, warning or open stops the export.
The source board is never saved by KiCad during these checks.

The optional `--case` flag requires a rectangular 1.6 mm board, straight
hot-swap switches and a south-facing bottom JST near the bottom edge.
Omit it for an electrical-only package. The 1.5 mm switch plate retains
the PCB through the switches. The perimeter M3 bolts clear the main PCB.
Cut the trial coupon first. DXF R12 files are unitless and intended for mm.

## Fit the rear USB board

Use the [C5-JSH revision 2b6c52a](https://github.com/Unified-Daughterboard/UDB-C-JSH/tree/2b6c52aa2de6f9f60ca99c6250e4bdf01e8f4eea)
and check the [case design notes](https://github.com/Unified-Daughterboard/Unified-Daughterboard.github.io/blob/main/info-designer-case.md).
See `Case/Mount.svg` for the cable path and `Case/Preview.svg` for the cuts.

1. Mount the daughterboard on the inside of the 3 mm insulating base at
   the rear center. Use four M2 screws on 2 mm spacers. Only `Base.dxf`
   has the four extra holes at 14 by 12.5 mm centers. Face components up.
2. Fit four 3 mm layers of `Frame.dxf` around the rear USB-C port and
   two 3 mm layers of `Upper.dxf` above them. This leaves a 22 by 12 mm
   opening. Check plug seating with the 2 mm recess.
3. Run a 1:1 JST-SH harness inside the case to the main PCB. The pocket
   near the space bar allows the wire to turn inside the closed front wall.
4. Check the real connector, cable bend, shield bonding, flex, fasteners and
   component heights before cutting a full set. The estimated 1.53 mm gap
   assumes at most 4.5 mm of main PCB projections above the daughterboard.
   `Case/Case.scad` shows the stack and a simplified daughterboard. The
   model omits the main PCB, switches, wire and fasteners.

Verification covers the exported files. It does not cover physical fit,
solderability, EMC, USB compliance, current draw or first power-up.

## Check the assembly side

Use the placement counts in `Order/Guide.html` and the Layer column in
`Manufacturing/CPL.csv` for the specific build. Bottom-only SMT means the
machine places parts only on the back. Order **two copper layers** in all
cases. Keep every part in `Manual.csv` separate, including the sockets and
the optional Pro Micro module. Check component orientation in the supplier's
placement preview, particularly for bottom-side parts. An empty front paste
plot is expected when the front SMT count is zero.
