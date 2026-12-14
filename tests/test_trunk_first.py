from smilepcb.keyboard_routing.trunk_first import feeder_windows


def test_windows_start_at_proved_outlet_and_retain_original_far_tail():
    port = dict(net='signal', exit_nm=[10_000_000, 7_000_000],
                heading_origin_nm=[11_000_000, 7_000_000], exit_layer=2)
    path = [(1_000_000, 7_000_000), (10_000_000, 7_000_000)]
    chains = [dict(net='signal', old_legs=[(2, path)], path=path, width=150000,
                   start_layer=2, end_layer=2, ids=['editable'])]
    rows = feeder_windows(chains, [port], (4_000_000, 0, 12_000_000, 12_000_000))
    assert len(rows) == 1
    row = rows[0]
    assert row['heading'] == (-1, 0)
    assert row['window']['source'] == (10_000_000, 7_000_000)
    assert row['window']['target'] == (4_000_000, 7_000_000)
    assert row['window']['suffix_legs'] == [(2, [(4_000_000, 7_000_000), (1_000_000, 7_000_000)])]
    assert feeder_windows(chains, [dict(port, exit_layer=0)],
                          (4_000_000, 0, 12_000_000, 12_000_000)) == []


def test_overlapping_subgroups_preserve_the_order_of_real_exits():
    from smilepcb.keyboard_routing.trunk_first import overlapping_groups

    rows = [dict(net=f'signal-{i}', heading=(1, 0), width=150000,
                 pad_position=(0, 500000*i), window=dict(target=(9_000_000, 500000*i)))
            for i in range(6)]
    groups = overlapping_groups(list(reversed(rows)))
    names = [tuple(row['net'] for row in group) for group in groups]
    assert ('signal-1', 'signal-2', 'signal-3', 'signal-4') in names
    assert ('signal-0', 'signal-1', 'signal-2', 'signal-3', 'signal-4', 'signal-5') in names
    assert len(names) == len(set(names))


def test_shorter_axes_keep_the_same_turn_and_leave_room_for_an_earlier_branch():
    from smilepcb.keyboard_routing.trunk_first import shorter_axes

    points = [(0, 0), (6_000_000, 0), (8_000_000, 2_000_000),
              (10_000_000, 4_000_000), (12_000_000, 6_000_000)]
    axis = [dict(kind='track', layer=2, end_layer=2, start=a, end=b)
            for a, b in zip(points, points[1:])]
    variants = shorter_axes(axis)
    assert variants == [axis[:2], axis[:3]]


def test_later_targets_rejoin_the_same_tail_at_its_first_nearby_corner():
    from smilepcb.keyboard_routing.bundle_window import slice_legs
    from smilepcb.keyboard_routing.trunk_first import later_branch_targets

    legs = [(2, [(0,0),(10_000_000,0),(16_000_000,6_000_000),(30_000_000,6_000_000)])]
    row = dict(net='A', window=slice_legs(legs,0,11_414_213.562373096))
    far = dict(net='B', window=slice_legs([(2, [(0,0),(30_000_000,0)])],0,11_000_000))
    variant = later_branch_targets([row,far], max_distance=10_000_000)
    assert variant[0]['window']['source'] == (0,0)
    assert variant[0]['window']['target'] == (16_000_000,6_000_000)
    assert variant[0]['window']['suffix_legs'] == [(2, [(16_000_000,6_000_000),(30_000_000,6_000_000)])]
    assert variant[1] is far


def test_target_search_bounds_allow_an_approach_from_past_the_target():
    from smilepcb.keyboard_routing.trunk_first import target_search_bounds

    bounds = (10, 10, 90, 90)
    board_bounds = (7, 0, 100, 95)
    assert target_search_bounds(bounds, board_bounds, [(10, 50), (50, 89)], 5) == (7, 10, 90, 94)
    assert target_search_bounds(bounds, board_bounds, [(35, 50)], 5) == bounds
