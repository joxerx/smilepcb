"""Pure placement tests for the mixed-bank plan."""
from smilepcb.keyboard_routing.trunk_plan import order_rows, plan_lanes


def corridor(sx,sy,local=False,gap=0):
    step=420000
    center=(30000000,40000000)
    def world(x,y):
        return center[0]+x*sx,center[1]+y*sy
    edge='S' if sy>0 else 'N'
    side='E' if sx>0 else 'W'
    columns=['p','q','s','t']
    pins={g:world(4100000,i*step) for i,g in enumerate(columns)}
    pins.update(a=world(1800000,4200000),b=world(1800000-step-gap,4200000))
    targets={'first':world(13000000,18000000),
             'second':world(12000000,500000 if local else 38000000)}
    arm=dict(pins=columns, x=world(15400000,0)[0], start=pins['p'][0])
    rows=[(edge,['a','b'])]
    mapping=order_rows(rows,list(targets),pins,targets,center)
    return plan_lanes({'arms':{side:arm}},rows,columns,mapping,pins,targets,center)


def test_reflected_trunks_use_actual_pitch_and_pin_order():
    for sx in (-1,1):
        for sy in (-1,1):
            plan,=corridor(sx,sy)
            assert plan['direction']==[sx,sy]
            assert plan['row_gpios']==['a','b']
            assert plan['pitch_nm']==420000
            assert plan['offsets_nm']==[-593970,-1187939]
            assert not plan['outside']


def test_requires_contiguous_pins_and_does_not_drag_local_row():
    assert not corridor(-1,-1,local=True)
    assert not corridor(1,1,gap=420000)


def test_order_follows_the_peel_and_preserves_signal_identity():
    pins={'a':(-2,4),'b':(-1,4),'c':(1,4)}
    targets={'far':(14,-200),'middle':(9,-100),'near':(12,-30)}
    assert order_rows([('S',list(pins))],list(targets),pins,targets,(0,0))=={
        'a':'near','b':'middle','c':'far'}
