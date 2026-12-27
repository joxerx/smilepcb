# Changelog

Changes are recorded here and on the GitHub Releases page.

## 2.4.0 (2026-12-27)

- Prefer bottom-only automated assembly for supported RGB designs while
  retaining both copper layers. Check the actual population in the order
  guide and the placement file before asking for a quote.
- Place the STM32 support and RGB parts beside the ordered column bundle
  where space permits. If the bay or local route fails, retry the original
  population with the same pin assignment and matrix bank plan.
- On experimental Pro Micro RP2040 RGB carriers, move the scan decoder
  and its bypass capacitor together. The module still mounts on the front
  by hand. Keep the original decoder side when required.
- Retry interrupted support connections within the routing deadline. On
  tilted carriers, check for crossing column drops before fixing a lane.
- Pass `--dual-smt` for the previous placement. With `build --spine-first`,
  use `--bottom-smt` to require bottom-only SMT. Electrical checks, QMK
  compilation and the independent refill check remain required for export.

## 2.3.0 (2026-12-27)

- Open [Builder](https://smile.limited/builder/) to import KLE, adjust keys
  and groups, preview the matrix, set per-key RGB and assign QMK keycodes.
  Save a portable project and select STM32 or experimental Pro Micro RP2040.
- Build a downloaded ZIP locally on Apple Silicon Macs. The launcher sets up
  pinned tools, verifies cached installations and shows progress in Terminal
  and an optional local browser view.
- Add `--project`, `--package` and [standalone export](docs/manufacturing.md).
  Review editable KiCad files, Gerbers and drills, BOM, CPL, firmware and
  an offline order and assembly guide together. Compatible straight STM32
  layouts can include an experimental layered MX case.
- Reuse matching saved-board checks within one build. Always run a fresh
  zone refill and DRC on the export copy. Verify the packaged files by hash.
- Improve matrix assignment on unlabeled, angled Pro Micro layouts.
  Pro Micro and case support remain experimental. Check fit and electrical
  requirements before fabricating a prototype.

## 2.2.1 (2026-12-26)

- Route parallel columns along angled key banks and thumb clusters in the
  experimental [Pro Micro workflow](docs/workflows/promicro.md). Keep the
  bottom-edge route when a shared path does not fit.
- Align row, power and RGB turns across fanned keys. Account for LED pad
  offsets, ground vias and socket clearance on steep steps.
- Add opt-in `--physical-rows` for coordinate-labeled angled layouts. Write
  the resulting scan assignments to `project/matrix-map.json` and use them
  for the schematic, PCB and QMK. The default keeps existing assignments.

## 2.2.0 (2026-12-25)

- Add the experimental [SparkFun Pro Micro RP2040 workflow](docs/workflows/promicro.md).
  The new `smilepcb promicro` command builds a two-layer KiCad project, BOM
  and QMK UF2. The existing `smilepcb build` command still targets STM32.
- Route angled switch banks with local row and LED runs and shared column
  lanes. Support switched per-key RGB using a 74HC138 matrix decoder.
- Allow direct scanning on angled banks without RGB when the rows and
  columns fit the module's 18 edge GPIOs.
- Refill zones and check saved boards against their schematics before
  compiling firmware. Physical fit, power and USB operation remain untested.

## 2.1.0 (2026-12-21)

- Fit the STM32 and USB daughterboard connector between switch sockets on
  compatible dense RGB grids. The inset router needs C++17. See
  [the routing guide](docs/auto-route.md) for outline and fallback behavior.
- Add separate VDDIO2 and VDDA reservoirs and guide support parts toward
  supply pins on imported cores. Passive footprints can vary with placement.
- Correct the TPS22917 timing capacitor connection to VIN. Check CT on any
  earlier PCB before fabrication. Regenerate the whole project and review
  [the assembly checklist](docs/compact-electrical.md) before substituting parts.
- Add an [RGB build report](docs/qualification/2.1.0.json) for the three
  bundled layouts. The boards have not been tested in hardware.
- Known limitation on rotated layouts. Some builds can take longer and
  produce shorter parallel runs near the controller than in 2.0.0.

## 2.0.0 (2026-12-20)

- Add [`--auto-route`](docs/auto-route.md) to select a router from the layout
  and record the choice in `selection.json`. Existing commands keep the
  general router. Use `--spine-first` to require the new circuit.
- Route repeated switch and LED cells with their rows and supply rails.
  Bring columns to the STM32 in parallel groups with shared bends.
- Retry eligible routing failures with the general engine from clean inputs.
  Keep failed copper separate. Tool, USB, ERC and firmware errors stop the build.
- Check the new circuit's BOM, GPIO assignments and firmware paths before
  switching. The two examples use 0402 passives and SOD-323 diodes.
- Refresh the [interactive replay](https://joxerx.github.io/smilepcb/?play=1)
  and [qualification report](docs/qualification/2.0.0.json) from two RGB builds.

## 1.4.1 (2026-12-19)

- Follow the local axes of rotated KLE groups when routing matrix lanes
  and per-key RGB. Align nearby runs across bends where clearance allows.
- Repair multiple blocked connections together when they share an obstacle.
  Keep the change only if the affected connections can be restored.
- Reuse the spatial index for fixed copper during junction cleanup.
  Recheck the new legs after each change and retain full checks for
  active or reserved controller exits.
- Rebuild [ANSI61 and Compact68 with RGB](docs/qualification/1.4.1.json)
  from KLE and refresh the [routing replay](https://joxerx.github.io/smilepcb/).
  Both examples retain their 1.4.0 tracks, vias and QMK binaries.

## 1.4.0 (2026-12-17)

- Support KLE rotation clusters in the STM32 workflow. Put `r`, `rx` and
  `ry` at the start of a row. Switches, stabilizers, diode placement and
  per-key RGB follow the key geometry.
- Group staggered keys into electrical rows independently of KLE cursor
  movements. Keep keycodes in serialized key order and check for overlap
  using the rotated key outlines.
- Allow longer searches across wider gaps in tilted rows within the same
  overall deadline. Existing build profiles and defaults are unchanged.
- Refresh the [ANSI61 and Compact68 RGB checks](docs/qualification/1.4.0.json)
  and interactive demo. See [rotated clusters](docs/workflows/stm32.md#rotated-clusters)
  for syntax, keymap review and limits.

## 1.3.0 (2026-12-16)

- Add opt-in CLI flags for faster ordered builds. Draft the matrix before
  STM32 placement with `--field-first`, then reuse verified groups with
  `--retain-field`.
- Probe MCU exits and budget early connections by search states with
  `--search-lookahead`. Avoid repeated A* work on unchanged copper islands
  when a finer search remains available.
- Try ground fill on a copy before repairing a final RGB rail with
  `--trial-fill`. Batch endpoint cleanup and bundle alignment with
  `--fast-finish`. Require independent connectivity and KiCad checks.
- Update the routing replay with four saved PCB states per example.
  The final state combines cleanup and fanout.
- Record full builds of 5:19 for ANSI61 RGB and 5:09 for Compact68 RGB.
  Both passed saved-copy ERC, DRC and connectivity checks and built QMK.
  Peak RSS increased on both examples. See the [measurement details](docs/qualification/1.3.0.json)
  and the [CLI command](README.md#build-from-kle).
- The ST40-derived 4x12 input exhausted the placement
  budget with RGB off on both 1.2.0 and 1.3.0.

## 1.2.0 (2026-12-16)

- Build from supported KLE and KLE-ng JSON with an optional keyboard config
  in the CLI and MCP. Infer a single US QMK layer, report disabled keys and
  save the generated config with the build inputs. Enable lighting with
  `--rgb` or keep using the RGB selection in an explicit config.
- Preview or save the inferred mapping with `smilepcb infer-config` before
  running the hardware tools.
- Route compatible USB launches through a shared bend with straight pad entries.
- Simplify generated hairpins and pad approaches on an isolated copy. Align
  matching matrix feeders through a common turn at constant pitch. Keep the
  original board if the result fails connectivity, ERC or DRC checks.
- Prune redundant generated matrix connections only when the affected pads
  stay connected. Restore the checked project if an optional cleanup times
  out while replacing files.
- Recognize conventional keypad keys when the keypad starts at a fractional
  KLE offset. Explicit keymaps keep their assignments.
- Refresh the interactive replay with both checked builds. The legend now
  identifies colors as signal groups.

## 1.1.0 — 2026-12-15

- Resume interrupted placement scans at the first unverified pose. Try
  half-step offsets on exhausted grids and consider how many actual
  columns each side of the controller can serve after a failed placement.
- Try other GPIO banks when a matrix outgrows its two lateral banks. Rebuild
  blocked feeder groups with their return paths, then check connectivity
  before committing the replacement.
- Give USB tuning its own time within the placement budget. Report incomplete
  checks explicitly when the verification deadline is reached.
- Reserve a reverse search for stranded LED connections and recheck ground
  after the fill. Keep the existing matrix and signal connections intact.

### Software checks

| Ordered RGB input | CLI wall time | Peak RSS | Vias | Grouped length |
| --- | ---: | ---: | ---: | ---: |
| ansi61-rgb | 11:37 | 1082 MiB | 385 | 54.3% |
| compact68-rgb | 10:39 | 1227 MiB | 427 | 53.5% |

Grouped length counts regular parallel runs near the controller across both
layers and all four sides. Both saved boards passed KiCad ERC, DRC,
schematic parity and connectivity checks under the documented project
rules. Both firmware builds completed.
See the [build report](docs/qualification/1.1.0.json) for exact options.

### Limits

Placement and routing use time budgets. The final placement and the length
of parallel runs can vary with CPU load. Dense 40% hot-swap RGB layouts
remain outside this qualification. The test profile disables the USB length
cap and preserves the single-layer and pair-skew checks. Physical operation,
signal integrity and production readiness require separate validation.

## 1.0.0 — 2026-12-14

- Add ordered matrices to the CLI and local MCP tool. Standard geometry
  remains the default.
- Group STM32 column escapes into parallel lanes with common 45 degree
  turns. Reconnect field branches and check the opposite bank after reflow.
- Try the row side first on eligible wide RGB layouts and allow obstructed
  branches to return to the original layer before the last turn.
- Check candidate ownership, connectivity and native rules before replacing
  a finished board. Report acceptance or fallback in `bank_reflow`.
- Support 3u MX keys with the matching pinned marbastlib stabilizer.
- Include [fresh ANSI61 and Compact68 RGB results](docs/qualification/1.0.0.json)
  with saved-board checks, matching QMK builds and copper comparisons.

## 0.3.0 — 2026-11-09

- Package the complete KLE-to-STM32 coordinator, native stage workers and input
  resources in both wheel and source distribution; retain source recipe wrappers.
- Add an explicit reference-style profile: opposite-face matrix roles,
  straight row trunks, vertical/45-degree column fields and grouped MCU feeders.
- Carry proved controller source/local ownership through matrix completion and
  retain actual contact/clearance checks across bounded local recovery.
- Reserve placement refinement time and distribute interrupted search samples
  across physical space instead of exhausting one narrow prefix.
- Reserve fresh connectivity-proof time inside local recovery deadlines and
  restore displaced connections in physical pad order; keep exact rollback.
- Expose the same generator through bounded, serialized CLI/MCP jobs with
  cancellation cleanup and explicit input/output/tool paths.
- Qualify fresh ANSI61/Compact68 RGB builds through zero native checks and
  matching clean QMK; include whole-command time and aggregate memory receipts.
  Dense 40% and ANSI104 RGB remain outside this scope; no hardware test is claimed.
- Preserve existing licenses, public source attribution and the documented
  five-category DRC rule scope.

## 0.2.0rc1 — 2026-10-31

Published experimental prerelease, qualified source `fc08beec`. Two ANSI61 and two
Compact68 fresh builds passed the documented native ERC/DRC/connectivity and
matching clean QMK gates on the recorded toolchain. The immutable
[release report](docs/qualification/0.2.0rc1.json) covers that runtime only;
it does not qualify the current installed collector changes. This older release
required its source recipe for full generation; its wheel carried core CLI/MCP.

- Make native component ordering depend on conductor geometry rather than
  random identities or iteration order.
- Preserve failed-attempt history across ordinary and provisional recovery.
- In turns mode, balance displacement cost and heuristic guidance to avoid
  cutting completed connections when a cheaper bypass is available.

- Index native copper artwork, text and footprint fields in both local
  collision oracles; exclude registration targets from physical milling edges.
- Apply the routed net's effective clearance as well as the obstacle's, including
  spatial searches across bucket boundaries.
- Add opt-in `--routing-quality turns`: positive bend cost, heading-aware grid
  labels, exact terminal leads and via heading reset. Legacy remains default.
- Forward the selected mode through native completion and recovery, and record
  whole-copper diagnostics. Both modes share USB preparation and the external
  global router's cost model.
- Add portable policy/driver and optional real KiCad geometry regressions.
- Reject same-side silkscreen collisions during support-component placement,
  including visible outlines outside otherwise separate courtyards.
- Score all remaining controller-interface constraints and cache conservative
  shape bounds before exact native checks, retaining the same search limits.
- Align generated non-plated-hole clearance with the native rule and the
  conservative DSN exchange geometry.
- Retain checked orthogonal/45-degree off-grid access geometry through DSN-safe
  grid search, so the exact exchange does not move a free-angle terminal lead.
- Disable fanout, autorouting and optimization explicitly during exchange
  preflight, so enabling the actual job's fanout cannot alter its proof input.
- Add a final bounded provisional search after geometric recovery: temporary
  topology exchanges, role-based return recovery and zero-only checked promotion
  within the existing completion deadline.
- Retire redundant completed-net interface tails before geometric recovery,
  retaining unfinished interfaces and exact native pad partitions.
- Reuse connected local return vias across preparation stages, retaining radius
  and solder-land guards instead of overlaying a second escape.
- Prefer actual signal contacts when packing controller supports.
- Try coupled, native-checked 45-degree USB joins before the existing fallback;
  retain source copper and the existing recipe length/skew envelope.

## 0.1.0 — 2026-10-23

Initial experimental developer release.

- Fresh ANSI61 and compact68 KLE workflows using STM32F072CBT6, MX hot-swap,
  Mini-E RGB, a USB-C daughterboard and two copper layers.
- Geometry-based placement/GPIO assignment, ordered native routing and bounded
  global recovery with exact exchange proofs.
- Native ERC/DRC, schematic parity, independent connectivity and matching clean
  QMK acceptance. Both supplied fresh layouts pass the recorded software gate.
- Local CLI/MCP transaction workflows for the supported synthetic profiles.
- Installation/reproduction guides, community-backed recipe references,
  contributor templates, lightweight unit/package CI and third-party notices.
- MIT license for original project code; bundled CAD assets retain CERN-OHL-P.

Hardware has not been fabricated or validated. The complete qualified workflow
requires a source checkout, not a general-purpose MCP keyboard generator.
See the supported scope and limitations in the [README](README.md).
