"""Rotated corridor geometry uses neither net numbering nor a board origin."""
from math import dist
import pytest

from smilepcb.keyboard_routing.tilted_bundles import (
    Guide, MM, guides, groups, proposals, preserves_pairs, relation, edges
)
from smilepcb.key_pose import turn


def point(x, y, angle=0):
    dx,dy = turn(x*MM, y*MM, angle)
    return 345678+round(dx), 8765432+round(dy)


def carrier(net, *path, face=2):
    return dict(net=net, layer=face, path=path, ids=list(range(len(path)-1)))


def test_no_framed_rows_no_rewrite():
    assert not list(guides({}))
    assert not list(guides(dict(tracks={},roles={},frame_pads={})))


@pytest.mark.parametrize('angle', [3.7, 9.5, -12, -6.25])
def test_led_and_matrix_access_move_together(angle):
    # Old pair has the same projected order and a common 0.5 mm step.
    a,b = point(0,0),point(17,0,angle)
    guide = Guide('row',2,a,b)
    y = (b[1]-a[1])/MM
    h = max(0,y)+.5
    def line(name,dy):
        return carrier(name,point(-4,h-4+dy),point(0,h+dy),
                       point(17,h+dy),point(21,h-4+dy))
    routes = [line('led',0),line('access',.5)]
    group, = groups(guide,routes[::-1])
    assert [s[1]['net'] for s in group]==['led','access']
    opts = list(proposals(guide, group))
    assert opts
    for _,moves,base,pitch in opts:
        assert len(moves)==2
        for index,m in enumerate(moves):
            assert m['path'][0]==m['new'][0] and m['path'][-1]==m['new'][-1]
            cosine,run,gap=relation(a,b,*m['new'][1:-1])
            assert cosine>1-1e-10 and run>10*MM
            assert abs(gap-base-index*pitch)<4


def test_a_turn_is_offset_perpendicular_to_both_legs():
    ref = Guide('guide',2,point(0,0),point(21,0,-6),point(-7,-7,-6))
    def lane(name,y):
        return carrier(name,point(-12,-6+y),point(-6,-6+y),point(0,y),
                       point(15,y),point(20,y-5))
    group, = groups(ref,[lane('a',.6),lane('b',1.1)])
    opts = list(proposals(ref,group))
    assert opts
    for _,moves,base,pitch in opts:
        for i,m in enumerate(moves):
            assert len(m['new'])==5
            for (p,q),(a,b) in zip(edges(m['new'][1:-1]),edges([ref.lead,ref.a,ref.b])):
                cosine,run,gap = relation(p,q,a,b)
                assert cosine>1-1e-10 and run>MM and abs(gap-base-i*pitch)<5


def test_same_face_only_and_no_new_wedges_or_loss_to_outside_pair():
    guide = Guide('row',2,point(0,0),point(20,0,-5))
    a,b = point(0,1),point(20,1)
    assert not list(groups(guide,[carrier('opposite',a,b,face=0)]))
    assert not list(groups(guide,[carrier('parallel',guide.a,guide.b)]))
    other=[('adjacent',point(0,1.5),point(20,1.5))]
    move=dict(net='changing',path=[a,b],new=[a,point(20,1,-5)])
    assert not preserves_pairs([move],other)
    assert preserves_pairs([move],[])
