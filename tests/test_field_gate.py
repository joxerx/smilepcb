"""Reflected field entries and equal-pitch second turns."""
from math import sqrt

import pytest

from smilepcb.keyboard_routing.field_gate import cross_back, fan_back, field_windows


@pytest.mark.parametrize('sx,sy',[(1,1),(1,-1),(-1,1),(-1,-1)])
def test_window_follows_first_usable_rank(sx,sy):
    def point(x,y):
        return 80000+sx*x, 50000+sy*y
    points = {'col':[point(5100,5500),point(5450,5500),point(6500,9500)],
              'rear':[point(5500,-6200)], 'row':[point(5000,4500)],
              'near':[point(4400,3300)], 'distant':[point(18000,5500)]}
    result = field_windows(points,set(points)-{'row'},(80000,50000),(sx,sy),5300,420)
    assert result==[dict(column='col',x_nm=[3840,6710],y_nm=5500)]


@pytest.mark.parametrize('pitch',[370000,420000,500000,635000])
def test_both_windows_hold_pitch_through_turn(pitch):
    diagonal=16100000
    for points in (list(fan_back(23400000,pitch,diagonal)),
                   list(cross_back(24500000,pitch,diagonal))):
        for (x,y),(u,v) in zip(points,points[1:]):
            assert abs(u-x)==pitch
            assert abs((u-v)-(x-y))/sqrt(2)==pytest.approx(pitch,abs=1)


def test_no_entry_when_column_misses_approach():
    assert not field_windows({'x':[(-1630,9400)]},['x'],(0,0),(1,1),1720,100)


def test_field_selects_bank_even_when_the_other_corner_is_nearer():
    from smilepcb.keyboard_routing.trunk_plan import plan_lanes
    banks={'arms':{'W':dict(pins=list('ABC'),x=-12000,start=-4000),
                   'E':dict(pins=list('DEF'),x=12000,start=4000)}}
    pins={g:(x,500*i) for x,group in ((-4000,'ABC'),(4000,'DEF')) for i,g in enumerate(group)}
    pins.update(a=(-2700,-4100),b=(-2200,-4100),c=(1600,-4100),d=(2100,-4100))
    targets={g:(20000,-i*18000) for i,g in enumerate('abcd',1)}
    args=(banks,[('N',list('abcd'))],list('ABCDEF'),{g:g for g in 'abcd'},pins,targets,(0,0))
    assert plan_lanes(*args)[0]['side']=='W'
    best=plan_lanes(*args,field_points={'signal':[(14400,-16000)]},column_nets=['signal'])[0]
    assert best['side']=='E'
    assert best['row_gpios']==['d','c']
