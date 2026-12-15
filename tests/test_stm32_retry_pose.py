from smilepcb.stm32 import core_pose_geometry as geometry
from smilepcb.stm32.generate import _next_core_grid_phase


def _sample_grid(phase):
    seen = []

    def oracle(pose, *, deadline):
        seen.append(tuple(pose['origin_nm']))
        return {'legal': False}

    geometry.balanced_pose_search(
        (0, 0, 20, 20), {'origin_nm': [10, 10], 'rotation_deg': 0},
        coarse_step_nm=10, min_step_nm=10, oracle=oracle,
        deadline=geometry.time.monotonic() + 10, max_evaluations=500,
        grid_phase=phase,
    )
    return set(seen)


def test_half_step_retry_adds_candidate_coverage_without_changing_bounds_or_resolution():
    original = _sample_grid(0)
    shifted_x = _sample_grid(1)
    shifted_y = _sample_grid(2)
    shifted_xy = _sample_grid(3)

    assert original == {(x, y) for x in (0, 10, 20) for y in (0, 10, 20)}
    baseline = {(10, 10)}
    assert shifted_x == {(x, y) for x in (0, 5, 15, 20) for y in (0, 10, 20)} | baseline
    assert shifted_y == {(x, y) for x in (0, 10, 20) for y in (0, 5, 15, 20)} | baseline
    assert shifted_xy == {(x, y) for x in (0, 5, 15, 20) for y in (0, 5, 15, 20)} | baseline
    assert shifted_x - original
    assert shifted_y - original
    assert shifted_xy - original
    old_interior = {(10, 10)}
    for grid in (shifted_x, shifted_y, shifted_xy):
        assert grid & old_interior == baseline
    for grid in (original, shifted_x, shifted_y, shifted_xy):
        xs = sorted({x for x, _ in grid})
        ys = sorted({y for _, y in grid})
        assert (xs[0], ys[0], xs[-1], ys[-1]) == (0, 0, 20, 20)
        assert max(b-a for a, b in zip(xs, xs[1:])) <= 10
        assert max(b-a for a, b in zip(ys, ys[1:])) <= 10


def test_retry_phase_requires_complete_no_legal_samples_search():
    failure = {'stop_reason': 'no_legal_samples', 'coverage_complete': True}
    assert [_next_core_grid_phase(i, failure, single_candidate=True) for i in range(4)] == [1, 2, 3, 0]
    assert _next_core_grid_phase(0, {**failure, 'coverage_complete': False}, single_candidate=True) == 0
    assert _next_core_grid_phase(1, {'stop_reason': 'deadline', 'coverage_complete': True}, single_candidate=True) == 0
    assert _next_core_grid_phase(1, failure, single_candidate=False) == 0


def test_resume_only_skips_proven_illegal_prefix_on_identical_lattice():
    baseline = {'origin_nm': [7, 7], 'rotation_deg': 0}

    def scan(resume=None, phase=0, fail=False):
        seen = []

        def oracle(pose, *, deadline):
            seen.append((*pose['origin_nm'], pose['rotation_deg']))
            if fail and len(seen) == 7:
                raise RuntimeError('unverified')
            return {'legal': False}

        result = geometry.balanced_pose_search(
            (0, 0, 20, 20), baseline, coarse_step_nm=10, min_step_nm=10,
            oracle=oracle, deadline=geometry.time.monotonic() + 10,
            max_evaluations=500, grid_phase=phase, grid_resume=resume)
        return seen, result['stats']

    all_poses, stats = scan(fail=True)
    cursor = stats['retry_prefix']
    assert cursor['illegal_prefix'] == 5
    later, stats = scan(cursor)
    assert later == all_poses[:1] + all_poses[6:]
    assert stats['coarse_reused'] == 5
    assert stats['coverage_complete']
    assert scan(cursor, phase=1)[1]['coarse_reused'] == 0
    assert scan({**cursor, 'illegal_prefix': -1})[0] == all_poses
