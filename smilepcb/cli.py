"""Small command-line entry point for the shared lab service."""
import argparse
import json
from .usb_policy import parse_usb_max_length_mm
from pathlib import Path


def plan_rgb(*args, **kwargs):
    from .service import plan_rgb as function
    return function(*args, **kwargs)


def main():
    parser = argparse.ArgumentParser(prog="smilepcb")
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("demo", "inspect", "plan-rgb", "plan-encoder", "preview", "apply", "verify", "check", "rollback-encoder"):
        sub = commands.add_parser(command)
        sub.add_argument("project", type=Path)
        if command in ("plan-rgb", "plan-encoder", "check"):
            sub.add_argument("--output", required=True, type=Path)
        if command in ("apply", "preview"):
            sub.add_argument("--plan", required=True, type=Path)
    preview = commands.add_parser('infer-config', help='Preview an editable US keymap from KLE JSON')
    preview.add_argument('--kle', required=True, type=Path)
    preview.add_argument('--output', type=Path, help='New JSON file (default: stdout)')
    preview.add_argument('--rgb', action='store_true', help='Enable per-key RGB')
    build = commands.add_parser('build', help='Build a new STM32 keyboard from KLE')
    inputs = build.add_mutually_exclusive_group(required=True)
    inputs.add_argument('--kle', type=Path)
    inputs.add_argument('--project', type=Path, help='Saved Builder project with KLE, RGB and QMK assignments')
    build.add_argument('--package', type=Path, help='Export a production package into this new folder after the build')
    build.add_argument('--case', action='store_true', help='Include an experimental MX case in --package')
    for name in ('tools','output'):
        build.add_argument('--'+name, required=True, type=Path)
    config_mode = build.add_mutually_exclusive_group()
    config_mode.add_argument('--config', type=Path, help='Explicit keyboard JSON instead of inferring a US keymap')
    config_mode.add_argument('--rgb', action='store_true', help='Enable per-key RGB with automatic configuration')
    controller = build.add_mutually_exclusive_group(required=True)
    controller.add_argument('--controller-source',type=Path)
    controller.add_argument('--spine-first',action='store_true',
                            help='Experimental paired matrix trunks with a built-in STM32 and switched RGB')
    population = build.add_mutually_exclusive_group()
    population.add_argument('--bottom-smt', action='store_true',
                            help='Require bottom-only SMT with --spine-first instead of falling back')
    population.add_argument('--dual-smt', action='store_true',
                            help='Use the original two-sided STM32 population')
    build.add_argument('--inset-frame',type=Path,help='Mechanical cuts and socket centres relative to the first switch')
    build.add_argument('--auto-route', action='store_true',
                       help='Choose paired trunks or general routing from geometry. Requires --controller-source for fallback.')
    build.add_argument('--component-corridors',action='store_true',help='Experimental controller-local corridors; requires --unified-controller-plan')
    build.add_argument('--unified-controller-plan',action='store_true',help='Experimental joint MCU source batch and required local closure')
    build.add_argument('--matrix-style', choices=('standard', 'ordered'), default='standard',
                       help='Prefer consistent stagger, pad-aligned rows and lateral column bundles')
    build.add_argument('--coherent-via-banks',action='store_true',help='Prefer grouped vias and try verified lateral bundles on ordered matrices')
    build.add_argument('--fast-finish', action='store_true',
                       help='Experimentally overlap cleanup on a copy with intermediate checks and batch the final polish')
    build.add_argument('--field-first', action='store_true',
                       help='Preview field copper before choosing the STM32 face and rotation. Requires ordered matrix and component corridors.')
    build.add_argument('--retain-field', action='store_true',
                       help='Reuse compatible field copper after placement. Implies --field-first.')
    build.add_argument('--trial-fill', action='store_true',
                       help='Try the ground fill on a copy before repairing a final RGB supply gap.')
    build.add_argument('--search-lookahead', action='store_true',
                       help='Probe MCU escapes, limit matrix feeders by expansions and skip stalled poses. Implies --field-first.')
    build.add_argument('--process-profile',default='fr4-2l-1oz-0p5-0p2',choices=('legacy-0p6-0p3','fr4-2l-1oz-0p5-0p2'))
    build.add_argument('--routing-quality', choices=('legacy','turns'),
                       help='Default turns. Automatic routing omits the bend penalty on rotated groups.')
    build.add_argument('--completion-budget-s',type=int,default=3600)
    build.add_argument('--placement-attempts',type=int,default=8)
    build.add_argument('--placement-budget-s',type=int,default=220,help='Staged placement seconds per attempt (220..1200)')
    build.add_argument('--usb-max-length-mm',type=parse_usb_max_length_mm,default=...,dest='usb_max_length_nm',help='Absolute USB geometry cap in mm (default 20); none removes only this cap, not DRC/skew checks')
    from .promicro import __main__ as promicro
    promicro.arguments(commands.add_parser('promicro',help='Experimental SparkFun Pro Micro RP2040 carrier'))
    package_cmd = commands.add_parser("package", help="Export fabrication, assembly, firmware and offline instructions")
    package_cmd.add_argument("--build", required=True, type=Path, help="Completed build directory")
    package_cmd.add_argument("--output", required=True, type=Path, help="New folder outside the build, also saves a ZIP")
    package_cmd.add_argument("--case", action="store_true", help="Include experimental sandwich case for rectangular MX layouts")
    package_cmd.add_argument("--kicad-cli", type=Path, help="Path to kicad-cli 10")
    args = parser.parse_args()
    if args.command in ("build", "promicro", "package"):
        from .build_progress import cli_progress
        with cli_progress():
            return _dispatch(parser, args)
    return _dispatch(parser, args)


def _dispatch(parser, args):
    from .build_progress import phase
    if args.command == 'promicro':
        from .promicro import __main__ as promicro
        return promicro.run(parser,args)
    if args.command == "package":
        import os
        import subprocess
        from .manufacturing import package
        try:
            cli = args.kicad_cli or os.environ.get("SMILEPCB_KICAD_CLI", "kicad-cli")
            stats = package(args.build, args.output, cli, args.case)
            phase(None)
            print(json.dumps(stats, indent=2))
        except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as error:
            parser.exit(1, f"Cannot package build. {error}\n")
        return
    if args.command == 'infer-config':
        try:
            from .stm32.generate import layout_inputs
            _, inputs = layout_inputs(args.kle, rgb=args.rgb)
            if args.output is None:
                print(inputs['keyboard.json'].decode(), end='')
            else:
                with args.output.open('xb') as target:
                    target.write(inputs['keyboard.json'])
        except (ValueError, OSError) as error:
            parser.exit(1, str(error) + '\n')
        return
    if args.command == 'build':
        import subprocess
        from .builder_project import build_inputs
        if args.project and (args.config or args.rgb):
            parser.error("--project already includes RGB and keycodes. Omit --rgb and --config.")
        if args.case and not args.package:
            parser.error("--case requires --package DIR")
        try:
            from .stm32.generate import generate_keyboard
            if args.package:
                from .manufacturing import check_destination, package
                from .check_handoff import CheckHandoff
                handoff = CheckHandoff()
                from .keyboard_tools import load_tools
                check_destination(args.output,args.package)
                kicad = Path(load_tools(args.tools)["kicad_app"])/"Contents/MacOS/kicad-cli"
            with build_inputs(args) as (kle, config):
                result = generate_keyboard(kle,config,args.tools,args.output,
                    controller_source=args.controller_source,
                    **({"check_handoff": handoff} if args.package else {}), **({'spine_first':True} if args.spine_first else {}),
                    **({'bottom_smt': args.bottom_smt} if args.bottom_smt or args.dual_smt else {}),
                    **({'inset_frame':args.inset_frame} if args.inset_frame else {}),
                    **({'auto_route':True} if args.auto_route else {}),process_profile=args.process_profile,
                    usb_max_length_nm=args.usb_max_length_nm,component_corridors=args.component_corridors,
                    matrix_style=args.matrix_style,rgb=args.rgb,fast_finish=args.fast_finish,field_first=args.field_first,retain_field=args.retain_field,
                    trial_fill=args.trial_fill,search_lookahead=args.search_lookahead,
                    routing_quality=args.routing_quality or (... if args.auto_route else 'turns'),
                    completion_budget_s=args.completion_budget_s,
                    placement_attempts=args.placement_attempts,placement_budget_s=args.placement_budget_s,coherent_via_banks=args.coherent_via_banks,unified_controller_plan=args.unified_controller_plan)
            if args.package:
                if not result.get("complete"):
                    raise ValueError("Build incomplete. No package exported.")
                try:
                    stats = package(args.output,args.package,kicad,args.case,handoff=handoff)
                except (ValueError,OSError,KeyError,subprocess.TimeoutExpired) as error:
                    raise ValueError(f"Build saved in {args.output}. Retry only the package step. {error}") from error
                result = dict(result, package=dict(path=str(args.package),summary=stats))
        except (ValueError,OSError,RuntimeError) as error:
            parser.exit(1,str(error)+'\n')
        phase(None)
        print(json.dumps(result,indent=2))
        return
    from .service import apply_plan, create_fixture, inspect_project, verify_project
    from .encoder import plan_encoder, preview_plan, rollback_encoder
    try:
        if args.command == "demo":
            result = create_fixture(args.project)
            result = {"project": str(args.project.resolve()), "footprints": len(result["footprints"]), "tracks_vias": len(result["tracks"])}
        elif args.command == "inspect":
            result = inspect_project(args.project)
            result = {"rgb_installed": result["rgb_installed"], "encoder_installed": result.get('encoder_installed', False),
                      "footprints": len(result["board"]["footprints"]), "tracks_vias": len(result["board"]["tracks"]), "source_hashes": result["hashes"]}
        elif args.command in ("plan-rgb", "plan-encoder"):
            result = plan_rgb(args.project) if args.command == 'plan-rgb' else plan_encoder(args.project)
            with args.output.open("x", encoding="utf-8") as output:
                output.write(json.dumps(result, indent=2) + "\n")
            result = {"plan": str(args.output.resolve()), "status": result["status"], "block": result["block"]}
        elif args.command == "apply":
            result = apply_plan(args.project, json.loads(args.plan.read_text()))
        elif args.command == 'preview':
            result = preview_plan(args.project, json.loads(args.plan.read_text()))
        elif args.command == 'rollback-encoder':
            result = rollback_encoder(args.project)
        elif args.command == "check":
            from .checks import check_rules
            reports = check_rules(args.project, args.output)
            result = {"reports": str(args.output.resolve()), "erc": reports["erc"]["counts"],
                      "drc": reports["drc"]["counts"], "schematic_parity_issues": len(reports["drc"]["schematic_parity"]),
                      "unconnected_items": len(reports["drc"]["unconnected_items"]),
                      "rule_checks_passed": reports["rule_checks_passed"], "fabrication_ready": reports["fabrication_ready"]}
        else:
            result = verify_project(args.project)
    except (ValueError, OSError) as error:
        parser.exit(1, str(error) + "\n")
    print(json.dumps(result, indent=2))
    if args.command == "check" and not result["rule_checks_passed"]:
        raise SystemExit(5)


if __name__ == "__main__":
    main()
