from smilepcb.keyboard_routing.bundle_blocker_detours import bridge_groups, shared_paths


def coupon():
    tracks = {}
    for lane, net in enumerate(('amber', 'lime', 'indigo')):
        shift = lane * 500_000
        near, far = (11_000_000 + shift, shift), (10_000_000 + shift, 1_000_000 + shift)
        def segment(name, layer, a, b):
            tracks[net+name] = dict(net=net, layer=layer, width=150_000, start=a, end=b,
                                   locked=False, **{'class':'PCB_TRACK'})
        segment('-near', 2, near, (15_000_000, shift))
        segment('-far', 2, far, (0, 1_000_000 + shift))
        segment('-jump', 0, near, far)
        for key,point in (('-v1', near), ('-v2', far)):
            tracks[net+key] = dict(net=net, layer=0, start=point, end=point,
                                   top=0, bottom=2, locked=False, **{'class':'PCB_VIA'})
    return tracks


def test_detects_ordered_bridges_from_geometry_and_never_uses_protected_lanes():
    tracks = coupon()
    args = dict(nets={'amber', 'lime', 'indigo'}, face=2, bounds=(5_000_000,-3_000_000,16_000_000,4_000_000))
    groups = bridge_groups(tracks, protected=set(), **args)
    assert [lane.net for lane in groups[0]] == ['amber', 'lime', 'indigo']
    assert [lane.net for lane in bridge_groups(tracks, protected={'indigo-v1'}, **args)[0]] == ['amber', 'lime']
    assert not bridge_groups(tracks, protected={'lime-near'}, **args)


def test_replaces_bridges_with_parallel_offset_paths_between_same_anchors():
    group = bridge_groups(coupon(), nets={'amber','lime','indigo'}, face=2, protected=set(),
                          bounds=(5_000_000,-3_000_000,16_000_000,4_000_000))[0]
    paths = shared_paths(group, 8_000_000)
    assert paths[0] == [(0,1_000_000),(8_000_000,1_000_000),(9_000_000,0),(15_000_000,0)]
    assert paths[1][0] == (0,1_500_000) and paths[1][-1] == (15_000_000,500_000)
    assert paths[1][1][0] - paths[0][1][0] == 207_107
