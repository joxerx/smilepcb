from types import SimpleNamespace
import pytest

class Pad:
    def __init__(self,x,y):self.position=SimpleNamespace(x=x,y=y)
    def GetPosition(self):return self.position

@pytest.mark.parametrize('points,sizes',[
    ([(0,0),(3,0),(13,12),(16,12)],[2,2]),
    ([(0,0),(3,0),(6,4),(9,4)],[2,2]),
    ([(0,0),(3,0),(6,0)],[3]),
    ([(1,2),(1,2)],[2]),
    ([(1,2)],[1]),
    ([],[]),
])
def test_physical_clusters_use_real_gaps_and_stagger(points,sizes):
    from smilepcb.keyboard_routing.row_clusters import physical_clusters
    pads=[Pad(*q) for q in points]
    result=physical_clusters(list(reversed(pads)))
    assert [len(group) for group in result]==sizes
    assert [(q.position.x,q.position.y) for group in result for q in group]==sorted(points)


def test_row_clusters_split_at_a_blocked_link_even_when_spacing_is_regular():
    from smilepcb.keyboard_routing.row_clusters import physical_clusters

    pads = [Pad(x,0) for x in (0,10,20,30,40,50)]
    groups = physical_clusters(pads, clear_span=lambda a,b: not (a[0] < 25 < b[0]))
    assert [[pad.position.x for pad in group] for group in groups] == [[0,10,20],[30,40,50]]
