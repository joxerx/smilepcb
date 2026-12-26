"""One-build bridge between native checks and a byte-identical order copy.

Only the current process can supply prior results. Standalone exports and
cross-build calls never read evidence out of a project or a results folder.
"""
from hashlib import sha256
from pathlib import Path
import json

FLAGS = ("--format", "json", "--severity-all", "--exit-code-violations")
BOARD_FLAGS = ("--schematic-parity", "--all-track-errors")


def fingerprint(project, executable, env):
    """Bind the checks to all KiCad input files, library resolution and CLI."""
    root = Path(project).resolve()
    cli = Path(executable).resolve()
    config = Path(env["KICAD_CONFIG_HOME"]) / "10.0"
    files = {}
    for path in root.rglob("*"):
        if path.is_symlink():
            return None
        if path.suffix in (".kicad_pcb", ".kicad_sch", ".kicad_pro", ".kicad_dru",
                           ".kicad_mod", ".kicad_sym", ".kicad_wks", ".lib", ".dcm") or path.name in (
                               "fp-lib-table", "sym-lib-table"):
            files[path.relative_to(root).as_posix()] = sha256(path.read_bytes()).hexdigest()
    if not {"keyboard.kicad_pcb", "keyboard.kicad_sch", "keyboard.kicad_pro"} <= files.keys():
        return None
    # scoped_footprint_table expands KIPRJMOD to the actual project directory.
    # The export copy has its own root, but must resolve the same local parts.
    tables = {}
    for name in ("fp-lib-table", "sym-lib-table"):
        table = (config/name).read_bytes().replace(bytes(root)+b"/", b"${KIPRJMOD}/")
        tables[name] = sha256(table).hexdigest()
    spec = dict(inputs=files, tables=tables, binary=sha256(cli.read_bytes()).hexdigest(),
                executable=str(cli), flags=FLAGS + BOARD_FLAGS,
                libraries={k:v for k,v in env.items() if k.startswith("KICAD10_")})
    return sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()


class CheckHandoff:
    """Retain exact report bytes, never trust mutable files from a prior run."""

    def __init__(self):
        self._accepted = None

    def capture(self, before, after, reports):
        self._accepted = None
        if not before or before != after:
            return
        erc, drc = (json.loads(data) for data in reports)
        if (not erc["sheets"] or any(s["violations"] for s in erc["sheets"])
                or drc["violations"] or drc["unconnected_items"] or drc["schematic_parity"]):
            return
        self._accepted = (before, tuple(reports))

    def matching(self, current):
        if self._accepted and self._accepted[0] == current:
            return self._accepted[1]
        return None
