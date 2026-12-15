from smilepcb.keyboard_routing.corner_cleanup import alternatives, corners, retained_ends
from smilepcb.keyboard_routing.bundle_geometry import paths_clear
from smilepcb.keyboard_routing.polish_geometry import shape_score


def test_small_return_can_go_straight_to_a_trunk():
    assert alternatives([(0, 0), (-4, 4), (0, 8), (0, 14)], 2) == [((0, 0), (0, 14))]


def test_shortcuts_retain_ends_and_cannot_fold_back():
    chain = [(45, 50), (4, 50), (1, 47), (15, 47), (26, 36), (40, 36), (57, 19)]
    proposals = alternatives(chain, 2)
    assert proposals
    for p in proposals:
        assert (p[0], p[-1]) == (chain[0], chain[-1])
        assert paths_clear([p], [2], 0)
        assert not corners(p, 2)
        assert shape_score(p, 0) <= shape_score(chain, 0)


def test_preserve_deliberate_45_degree_bundle():
    assert not alternatives([(0, 0), (10, 0), (14, 4), (25, 4)], 2)


def test_straight_pad_entry_removes_a_turn_within_the_pad():
    path = [(0, 0), (16, 16), (28, 16), (32, 12)]
    assert not alternatives(path, 2)
    options = alternatives(path, 2, pads={path[-1]: (14, 10)})
    assert options[0] == ((0, 0), (12, 12), (32, 12))
    assert not alternatives(path, 2, lambda q: 100 if q == path else 0,
                            pads={path[-1]: (14, 10)})


def test_old_contacts_only_apply_along_copper_already_present():
    old = [(0, 0), (12, 12), (14, 12), (22, 4)]
    new = [(0, 0), (8, 8), (18, 8), (22, 4)]
    assert list(retained_ends(old, new)) == [(new[0], new[1]), (new[-2], new[-1])]
    # Extension and a different departure on the same terminal must be checked.
    assert not list(retained_ends(old, [(0, 0), (14, 14), (22, 14), (22, 4)]))


def test_distant_right_angle_does_not_block_a_pad_approach():
    path = [(0, 0), (50, 0), (70, 20), (90, 0), (130, 0),
            (136, -6), (160, -6), (160, 0), (158, 2), (158, 5), (157, 6)]
    options = alternatives(path, 2, pads={path[-1]: (12, 6)})
    assert any((66, 16) in p and (74, 16) in p and
               p[-2][0] == p[-1][0] and not corners(p, 2) for p in options)


def test_return_between_opposing_runs_has_no_new_sharp_corner():
    chain = [(0, 0), (40, 0), (45, 5), (40, 10), (40, 11), (39, 12), (12, 12)]
    for rotation in range(4):
        proposals = alternatives(chain, 2)
        axis = 1 - rotation % 2
        assert any(p[1][axis] == p[0][axis] and p[-2][axis] == p[-1][axis] and
                   not corners(p, 2) for p in proposals)
        chain = [(-y, x) for x, y in chain]


def test_short_staircase_rejoins_both_rails_at_one_turn():
    path = [(0, 0), (50, 0), (54, -4), (58, -4), (74, -20), (100, -20)]
    assert alternatives(path, 2) == [((0, 0), (54, 0), (74, -20), (100, -20))]
    assert not alternatives(path, 2, coverage=lambda q: len(q))
    assert not alternatives([(0, 0), (50, 0), (64, -14), (80, -14), (90, -24)], 2)
