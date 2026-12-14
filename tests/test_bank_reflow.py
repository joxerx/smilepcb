import math
import os
from pathlib import Path
import subprocess

import pytest

from smilepcb.keyboard_routing.bank_geometry import clean_port_path
from smilepcb.keyboard_routing.bank_reflow_geometry import (
    branch_order, covers, envelope, extend, fan, spread, sweeps,
)


@pytest.mark.parametrize("sign", [-1, 1])
@pytest.mark.parametrize("shift", [-850000, 0, 850000])
@pytest.mark.parametrize("count", [3, 5, 8])
def test_normal_pitch_survives_shared_bends(sign, shift, count):
    starts = [(sign * 4000000, i * 500000) for i in range(count)]
    base = fan(starts, sign, 400000, 100000, 1000000)
    paths = list(extend(base, sign, sign*11000000, shift, sign*20000000))
    exits = list(spread(paths, sign, 560000))
    assert len(paths) == len(exits) == count
    offsets = []
    for i, (path, exit_path) in enumerate(zip(paths, exits)):
        assert path[0] == starts[i] and path[-1] == exit_path[0]
        assert clean_port_path(path + exit_path[1:])
        assert path[-1] == (sign*20000000, 100000+i*400000+shift)
        if shift:
            a, b = path[-3:-1]
            assert (b[0]-a[0]) * sign == abs(shift)
            offsets.append(a[1] - sign * (1 if shift > 0 else -1) * a[0])
    for a, b in zip(offsets, offsets[1:]):
        assert (b-a)/math.sqrt(2) == pytest.approx(400000, abs=1)
    for a, b in zip(exits, exits[1:]):
        assert b[-1][1] - a[-1][1] == 560000


def test_branch_priority_uses_physical_targets():
    starts = [(10, y) for y in range(4)]
    goals = [(0, (24, 5)), (0, (22, -2)), (0, (14, 11)), (1, (20, -1))]
    assert branch_order(starts, goals, 0) == [2, 3, 1, 0]


@pytest.mark.parametrize("end", [(13, 4), (-17, 6), (-17, -6), (13, -4)])
def test_moving_diagonal_does_not_add_detours(end):
    paths = list(sweeps((0, 0), end, 2))
    assert len(paths) > 2
    for path in paths:
        assert clean_port_path(path)
        assert sum(math.dist(a,b) for a,b in zip(path,path[1:])) == pytest.approx(
            abs(end[0]) + (math.sqrt(2)-1) * abs(end[1]))


def test_envelope_ignores_wide_keys_and_stagger():
    assert envelope([(0, 0), (18, 0), (36, 0), (9, 18), (72, 18)], 2) == 18
    with pytest.raises(ValueError):
        envelope([(10, 10)], 1)


def test_reuse_existing_copper_only_when_collinear_and_inside():
    assert covers((3, 0), (3, 20), (3, 5))
    assert covers((40, 23), (20, 3), (22, 5))
    assert not covers((3, 0), (3, 20), (4, 5))
    assert not covers((3, 0), (3, 20), (3, 21))


def test_refuse_to_replace_source_or_existing_output(tmp_path):
    native = os.environ.get("SMILEPCB_KICAD_PYTHON")
    if not native:
        pytest.skip("Select native KiCad interpreter")
    src, dst = [tmp_path / (name + ".kicad_pcb") for name in ("src", "dst")]
    src.write_bytes(b"original")
    dst.write_bytes(b"protected")
    root = Path(__file__).resolve().parents[1]
    for dest in (src, dst):
        cp = subprocess.run([native, "-m", "smilepcb.keyboard_routing.bank_reflow", str(src), str(dest)],
                            cwd=root, capture_output=True, text=True)
        assert cp.returncode != 0 and "Expected a new" in cp.stderr
    assert src.read_bytes() == b"original" and dst.read_bytes() == b"protected"
