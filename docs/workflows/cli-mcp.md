# CLI and local MCP

Install the package from a source checkout or a wheel from GitHub Releases.
This version is not published on PyPI. Native operations need the tested macOS
KiCad installation; package installation does not install KiCad.

## Synthetic RGB transaction

Run from the repository root with a new output directory:

```sh
export SMILEPCB_KICAD_APP=/Applications/KiCad/KiCad.app
mkdir -p .lab
.venv/bin/smilepcb demo .lab/carrier
.venv/bin/smilepcb plan-rgb .lab/carrier --output .lab/rgb-plan.json
.venv/bin/smilepcb apply .lab/carrier --plan .lab/rgb-plan.json
.venv/bin/smilepcb verify .lab/carrier
```

This checks a bounded six-key transaction, preserves original copper and verifies
its structural invariants. The carrier remains partly unrouted: `verify` does
not mean ERC/DRC-clean. To obtain native findings:

```sh
.venv/bin/smilepcb check .lab/carrier --output .lab/carrier-checks
```

`check` returns nonzero for remaining findings. This is distinct from the full
[STM32 recipe](stm32.md), whose acceptance also requires clean firmware.

## MCP connection

Run the stdio server with an absolute workspace path:

```sh
.venv/bin/smilepcb-mcp --workspace "$PWD/.lab"
```

An MCP client's configuration can use the following shape; replace all paths:

```json
{
  "mcpServers": {
    "smilepcb": {
      "command": "/absolute/path/to/smilepcb/.venv/bin/smilepcb-mcp",
      "args": ["--workspace", "/absolute/path/to/smilepcb/.lab"],
      "env": {"SMILEPCB_KICAD_APP": "/Applications/KiCad/KiCad.app"}
    }
  }
}
```

Tools: `inspect`, `plan_add_rgb`, `apply_rgb_plan`, `plan_add_encoder`,
`preview_plan`, `apply_encoder_plan`, `rollback_encoder` and `verify`.
Requests must stay inside the workspace. The server supports bounded synthetic
profiles, not arbitrary imported boards. Encoder operations additionally require
the exact supported fixture state and reject other inputs; the RGB demo is the
self-contained introductory example in this release.

## Fresh STM32 generation

The installed CLI and MCP tool `generate_keyboard` use the same generator.
In the development version you can omit `config` to infer a single US QMK
layer from standard KLE or KLE-ng JSON. Set `"rgb": true` for lighting in
that mode. With an explicit config, leave lighting to the file. Check
`inferred_config.disabled_key_ids` for keys assigned `KC_NO`. The
[STM32 input guide](stm32.md#inputs-and-run) lists the supported geometry.
The example below selects the ordered 1.0.0 RGB profile. Omit
`matrix_style` to keep the standard geometry. The explicit null USB length
cap retains clearance, skew and connectivity checks. Omitting that option
keeps the 20 mm limit.

Provision the pinned public donor and external tool config explicitly as in the
[STM32 guide](stm32.md). Put KLE/config/tool JSON and the donor directory inside
your MCP workspace. A generation request uses these parameters:

```json
{
  "kle": "layout.kle.json",
  "config": "keyboard.json",
  "tools": "tools.json",
  "controller_source": "sources/le-chiffre",
  "output": "build/new-keyboard",
  "process_profile": "fr4-2l-1oz-0p5-0p2",
  "routing_quality": "legacy",
  "matrix_style": "ordered",
  "coherent_via_banks": true,
  "unified_controller_plan": true,
  "component_corridors": true,
  "usb_max_length_nm": null,
  "placement_attempts": 4,
  "placement_budget_s": 600,
  "completion_budget_s": 600
}
```

All paths resolve within the configured workspace; symlink escapes and existing
output are rejected before starting. The tool does not download sources or flash
hardware. One generation or synthetic transaction job runs at a time. A client
must allow enough time for the requested stage budgets. Cancellation
stops owned stages and reaps separately grouped QMK processes before
the next job can start. Failed jobs retain diagnostics. Use a fresh
output directory when retrying.

Only a final native-rule/connectivity/matching-QMK result is complete. The same
software-versus-hardware and layout limitations in the STM32 guide apply.
