"""Frame geometry must follow physical keys, including mirrored halves."""
import pytest

from smilepcb.key_pose import turn
from smilepcb.keyboard_routing.cluster_axes import LinkFrame, cluster_axes, common_angle
from smilepcb.keyboard_routing.cluster_rows import plan_lane
from smilepcb.keyboard_routing.field_contract import capture, validate
from smilepcb.keyboard_routing.field_policy import FieldPathPolicy


def key(i, x, angle=0):
    return dict(id=i, center_mm=(x, 20), size_u=(1,1), angle_deg=angle)


def test_axis_aligned_layout_keeps_original_planner():
    assert not cluster_axes([key(1,0),key(2,19.05)])


def test_physical_groups_independent_of_net_and_key_order():
    keys = [key(i, x, a) for i,x,a in [(1,0,12),(2,19,12),(3,38,12),(4,57,-12),(5,76,348),(6,180,12)]]
    groups = cluster_axes(keys)
    assert groups == cluster_axes(keys[::-1])
    assert common_angle(groups[1],groups[3]) == 12
    assert common_angle(groups[4],groups[5]) == -12
    assert not common_angle(groups[3],groups[4])
    assert not common_angle(groups[6],groups[1])


@pytest.mark.parametrize('angle', [7,-7,15.25,-30,37,353,103])
def test_one_exact_leg_per_straight_column(angle):
    a = 12543567, 59872312
    x,y = turn(0,19_050_000,angle)
    b = a[0]+round(x)+1, a[1]+round(y)
    frame = LinkFrame(a,b,angle)
    assert next(frame.candidates(True)) == [a,b]
    assert FieldPathPolicy('column',angle).accepts_path([a,b])
    horizontal = tuple(round(v) for v in turn(19_050_000,0,angle))
    assert not FieldPathPolicy('column',angle).accepts_path([(0,0),horizontal])


def test_row_can_move_whole_lane_above_obstruction():
    pts = [(0,0),(19_050_000,0),(38_100_000,0)]
    plan = plan_lane(pts,0,lambda line: all(y<=0 for x,y in line))
    assert [paths[-1][0] for paths in plan] == pts
    assert len({paths[-1][-1][1] for paths in plan}) == 1
    assert all(plan[i][0]==[plan[i-1][-1][-1],plan[i][-1][-1]] for i in [1,2])
    assert plan_lane(pts,0,lambda _: False) is None


def test_angle_requires_matching_pad_evidence_and_native_direction():
    refs = ['SW1','SW2']
    state = {'tracks': {'t': {'class':'PCB_TRACK', 'start':[0,0], 'end':[-1000000,3732051], 'net':'n'}},
             'footprints': {r: {'ref':r,'rotation':165, 'pads':[{'uuid':r,'net':'n'}]} for r in refs}}
    report = dict(complete=True, roles={'t':'column_trunk'},owned_ids=['t'],
                  terminals={r:['columns','n'] for r in refs},frame_pads={'t':refs})
    assert validate(state,capture(state,report)) == ['t']
    state['footprints']['SW1']['rotation'] = 175
    with pytest.raises(ValueError):
        capture(state,report)
    report.pop('frame_pads')
    with pytest.raises(ValueError):
        capture(state,report)
