# Ordered routing in SmilePCB

Use the [tested CLI command](../README.md#build-from-kle) for the 1.3.0 speed options.
The [MCP job](workflows/cli-mcp.md#fresh-stm32-generation) supports the ordered matrix profile.
The standard matrix remains the default. The ordered geometry and path
cost options are independent. The two examples use `--matrix-style ordered`
and `--routing-quality legacy` together.

## Controller placement and matrix

On a wide ordered RGB matrix with row taps on a single side, the coherent
bank search tries that side first. Lateral feeders can then run alongside
the row trunks. The actual pad graph determines the copper faces.
The search can still try another controller pose.

The router checks the local core, USB and escape space before committing
the matrix. Row trunks follow horizontal corridors. Column trunks prefer
vertical runs and 45 degree diagonals on the opposite face. Controller
feeders can run horizontally to collect several columns. Through vias
provide short bridges where the preferred layer is obstructed.

## Finishing on a copy

With [the 1.3.0 options](workflows/stm32.md#faster-ordered-builds-in-130),
the router can clean up endpoints and align bundles on a copy while KiCad
checks the intermediate project. The saved candidate has to pass its own
connectivity and KiCad checks. The CLI records `fast_finish` in `result.json`.
The [replay](https://joxerx.github.io/smilepcb/) shows these changes together
in the Fanout step.

## Separate bank pass without `--fast-finish`

The build first checks a complete board with RGB, power, ground and
firmware. With `--coherent-via-banks` and `--matrix-style ordered` enabled,
the final pass looks for an eligible fragmented group of adjacent MCU pins.
It works on a copy of the checked project.

1. Trace the existing accesses from the package to field terminals.
   Retain the matrix trunks, USB and opposite bank.
2. Use package pitch, switch spacing, available space and process clearance
   to propose a shared corridor. Offset the 45 degree corners so the lanes
   keep their spacing measured perpendicular to each leg.
3. Reconnect outward and steep branches first. If a via cannot land by the
   terminal, try returning to the original layer along the vertical leg.
   Eligible local ground returns and test signals can move.
4. Verify generated copper ownership, retained geometry, controller
   interfaces, pad connectivity, GPIOs, key and LED centres, and USB lengths.
   Require clean saved-board ERC, DRC and schematic parity before promotion.

An accepted candidate records `bank_reflow.accepted: true` in
`result.json`. Its input is saved at `finished/bank-reflow/before.kicad_pcb`.
For a rejected candidate, inspect `bank_reflow.reason`. A successful build
can retain the previous checked board when the optional pass fails or runs
out of time. The final project always lives in `finished/project/` on success.

## Corner cleanup in 1.2.0

After the bank pass, the ordered router tries to simplify tight returns
and align bends in neighbouring lanes on a separate copy. It checks the
matrix, pad connections, USB lengths and native KiCad results again.
The original copper remains available in the checked project if the
candidate fails validation. See `corner_cleanup` in `result.json` for the
outcome and `finished/corner-cleanup/before.kicad_pcb` for the input to
an accepted pass.

## Reading the 1.0.0 comparison

![Before and after the lateral bank pass](qualification/1.0.0-bundles.png)

Both views use front coordinates and hide fills. The comparison isolates
the matrix on the MCU face within each run. The dashed cut is 20 mm to the
right of the controller centre. Counts measure adjacent runs that remain
connected to the controller on that face. A vertical cut through staggered
corners can intersect different orientations. For that reason the
[report](qualification/1.0.0.json) also measures normal pitch on the
individual legs of the shared turn.

## USB and verification scope

Both USB conductors stay on the controller face without vias.
`--usb-max-length-mm none` disables the absolute length cap for this profile.
The default is 20 mm. Clearance, pair skew and connectivity remain checked.
The software does not establish impedance or hardware performance.

The two reported builds start from packaged KLE inputs with no manual
placement overrides. The [rule scope](workflows/stm32.md#rule-scope) lists
five ignored categories. Dense 40% and ANSI104 RGB layouts have no 1.0.0
qualification. Available search time and native object ordering can affect
the outcome. See [0.3.0 measurements](qualification/0.3.0.json) for the
earlier profile.
