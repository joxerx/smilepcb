import pytest

from smilepcb.keyboard_routing.diagonal_junction import guides, proposals, shared_segments
from smilepcb.keyboard_routing.route_cohesion import MM, RouteIndex


def junction(transform=lambda x,y: (x,y), face=2, signal='RGB_76',
             opposite='COL24', opposite_width=150_000):
    def point(x,y):
        return tuple(round(q*MM) for q in transform(x,y))

    a = [point(9,2.5), point(3,2.5), point(1,.5), point(.5,.5), point(0,0)]
    b = [point(-2,2), point(0,0)]
    arms = [dict(net=signal, layer=l, path=q, width=150_000)
            for l,q in ((face,a), (2-face,b))]
    tracks = []
    for arm in [*arms, dict(net='ROW12', layer=face, width=150_000,
                            path=[point(-1,-1),point(5,5)]),
                dict(net=opposite, layer=face, width=opposite_width,
                     path=[point(-1,-.2),point(5,5.8)])]:
        for first,last in zip(arm['path'],arm['path'][1:]):
            tracks.append({'net':arm['net'], 'class':'PCB_TRACK', 'layer':arm['layer'],
                           'width':arm['width'], 'start':first, 'end':last})
    return dict(net=signal, arms=arms, origin=a[-1]), tracks


def rails(tracks):
    return guides(RouteIndex(dict(enumerate(tracks))))


@pytest.mark.parametrize('transform', [
    lambda x,y: (x,y), lambda x,y: (17-y,18+x), lambda x,y: (45-x,-16+y),
    lambda x,y: (y,x)])
@pytest.mark.parametrize('signal,face', [('RGB_76',2), ('+5V_RGB',0)])
def test_junction_realigns_both_faces_on_local_pitch(transform,signal,face):
    star, tracks = junction(transform,face,signal)
    *_,site,paths = min(proposals(star,rails(tracks)))
    assert site == tuple(round(q*MM) for q in transform(.4,-.4))
    assert len(paths[0]) == 3
    for old,new in zip(star['arms'],paths):
        assert old['path'][0] == new[0] and new[-1] == site


def test_equal_edge_gaps_with_a_wider_lane():
    star, tracks = junction(opposite_width=350_000)
    *_,site,paths = min(proposals(star,rails(tracks)))
    assert (site[0]-site[1])/2**.5 == pytest.approx(800_000/2**.5-100_000,abs=1)


def test_same_net_other_face_and_disjoint_pairs_are_not_a_triple():
    star, tracks = junction(opposite='RGB_76')
    assert not rails(tracks)
    star, tracks = junction()
    tracks[-1]['layer'] = 0
    assert not rails(tracks)
    tracks[-1].update(layer=2,start=(4*MM,4_800_000))
    assert not rails(tracks)


def test_do_not_move_a_branch_or_controller_pin():
    star, tracks = junction()
    group = rails(tracks)
    assert list(shared_segments(group,star['arms'][0]))
    assert not list(proposals(dict(star,arms=star['arms']+[star['arms'][0]]),group))
    assert not list(proposals(dict(star,net='COL42'),group))
    star['arms'][1]['path'][0] = (-MM,-MM)
    assert not list(proposals(star,group))
