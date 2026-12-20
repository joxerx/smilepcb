from math import sqrt

import pytest

from smilepcb.keyboard_routing.route_cohesion import MM, RouteIndex, candidates, improves


def track(name, a, b, layer=0, width=150_000):
    def nm(pt):
        return tuple(round(x*MM) for x in pt)
    return {'class': 'PCB_TRACK', 'layer': layer, 'net': name,
            'width': width, 'start': nm(a), 'end': nm(b), 'locked': False}


def via(name, pos):
    return {**track(name, pos, pos), 'class': 'PCB_VIA'}


def score(*rows):
    data = dict(enumerate(rows))
    return RouteIndex(data).summary(data)


def test_distant_overlaps_merged_once_with_width_and_face():
    data = [track('RGB_1', (108,0), (100,0)), track('+5V_RGB', (100,.5), (105,.5), width=450000),
            track('+5V_RGB', (103,.5), (108,.5), width=450000)]
    result = score(*data)
    for k in ('power','rgb'):
        values = result['groups'][k]
        assert values['parallel'] == values['length'] == values['weighted'] == 8*MM
    assert score(*data, *data) == result
    assert score(*data, track('ROW1', (100,-.4),(108,-.4)))['groups']['rgb']['parallel'] == 8*MM
    assert score(data[0], dict(data[0], layer=2), dict(data[2], layer=2))['groups']['rgb']['parallel'] == 5*MM


def test_ignore_same_signal_short_parallel_and_protected_usb():
    rows = [track('RGB_BUFFER',(0,0),(10,0)), track('RGB_BUFFER',(0,.4),(10,.4)),
            track('GND',(0,.75),(1.99,.75)), track('USB_DP',(0,-.4),(10,-.4))]
    assert score(*rows)['groups']['rgb']['parallel'] == 0


def test_prefer_uninterrupted_neighbor_over_many_short_neighbours():
    a = track('GND', (0,0), (16,0))
    continuous = score(a, track('RGB_2', (0,.4),(16,.4)))['groups']['power']
    fragmented = score(a, *(track('RGB_'+str(i), (4*i,.4), (4*i+4,.4)) for i in range(4)))['groups']['power']
    assert continuous['weighted'] == fragmented['weighted']
    assert continuous['continuous'] > fragmented['continuous']


def test_real_via_pair_and_common_turn():
    rows = []
    for net, y in (('ROW6',0),('RGB_DATA',.7)):
        rows.extend([track(net,(-5,y),(0,y)), track(net,(0,y),(5,y),2)])
    assert score(*rows,via('ROW6',(0,0)))['via_members'] == 0
    assert score(*rows,via('ROW6',(0,0)),via('RGB_DATA',(0,.7)))['via_members'] == 2
    bends = []
    for net, y in (('COL2',0),('+3V3',.4)):
        x = 6-y*(sqrt(2)-1)
        bends.extend([track(net,(0,y),(x,y)), track(net,(x,y),(x+6,y+6))])
    s = score(*bends)
    assert s['shared_turns'] == 1 and s['members'] == 2
    assert not improves(s, dict(s, score=s['score']+1, members=1))


@pytest.mark.parametrize('name', ['RGB_15', '+5V_RGB', 'GND'])
@pytest.mark.parametrize('axis', [0,1])
def test_follow_remote_rail_without_moving_terminals(name, axis):
    def point(x,y):
        return (y,x) if axis else (x,y)
    old = [point(98,0), point(99,1), point(111,1), point(112,0)]
    rows = [track(name,a,b) for a,b in zip(old,old[1:])]
    guide = track('ROW7',point(99,0),point(111,0))
    index = RouteIndex(dict(enumerate([*rows,guide])))
    chain = dict(net=name, layer=0, width=150000,
                 path=[r['start'] for r in rows]+[rows[-1]['end']])
    gain, path = candidates(index,chain,170000)[0]
    assert gain > 0 and path[0] == chain['path'][0] and path[-1] == chain['path'][-1]
    assert abs(path[1][1-axis]) == 350000
    assert not candidates(index, dict(chain,layer=2), 170000)


def test_improvement_on_one_family_cannot_buy_loss_on_another():
    a = score(track('ROW1',(0,0),(6,0)),track('RGB_1',(0,.4),(6,.4)))
    b = score(track('ROW1',(0,0),(6,0)),track('GND',(0,.4),(6,.4)))
    assert not improves(a, dict(b, score=a['score']+1))
