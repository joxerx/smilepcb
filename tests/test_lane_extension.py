"""Generated fields only. Use synthetic, displaced and mirrored geometry."""
from copy import deepcopy
from math import dist

import pytest

from smilepcb.key_pose import turn
from smilepcb.keyboard_routing.field_contract import capture, validate
from smilepcb.keyboard_routing.joint_repair_contract import replace_field
from smilepcb.keyboard_routing.lane_extension import (
    bank_approaches, companions, continuations,
)
from smilepcb.keyboard_routing.tilted_bundles import MM, preserves_pairs, relation


def point(x, y, angle=0):
    a,b = turn(x*MM, y*MM, angle)
    return 732131 + round(a), -4702462 + round(b)


def chain(prefix, net, points, *, layer=2):
    return {prefix+str(i): dict(net=net, layer=layer, width=150000, locked=False,
                               start=a, end=b, **{'class':'PCB_TRACK'})
            for i,(a,b) in enumerate(zip(points,points[1:]))}


@pytest.mark.parametrize('angle', [4.25,-8.5])
def test_continues_coupled_neighbors_and_never_moves_a_branch(angle):
    a,b = point(0,0),point(15,0,angle)
    guide = chain('g','guide',[a,b])
    field = dict(tracks=guide, roles={'g0':'row_link'}, frame_pads={'g0':['p','q']})
    def lane(uid, name, y):
        return chain(uid,name,[point(-4,y-4),point(0,y),point(15,y),point(19,y-4)])
    tracks = {**guide, **lane('x','first',2), **lane('y','next',2.65)}
    options = list(continuations(field,tracks,tracks.keys()-guide.keys()))
    assert options
    for _,moves,ref,base,step in options:
        assert len(moves)==2
        for i,m in enumerate(moves):
            assert m['path'][::3]==m['new'][::3]
            cosine,run,gap = relation(ref.a,ref.b,*m['new'][1:3])
            assert cosine>1-1e-10 and run>8*MM and abs(gap-base-step*i)<3
    tracks.update(chain('z','first',[point(0,2),point(-1,3)]))
    assert not list(continuations(field,tracks,{'x0','x1','x2'}))


def scene():
    pts = [point(x,y,5) for x,y in [(-4,-4),(0,0),(15,0),(15,-5)]]
    rows = chain('r','sense',pts)
    tracks = dict(rows)
    for i in range(3):
        y = 2+.5*i
        tracks.update(chain('rail'+str(i),'bank'+str(i),[point(-5,y),point(25,y)]))
    roles = {u:'row_link' if u in rows else 'column_access' for u in tracks}
    pair = ['D7','D9']
    pads = {r:dict(ref=r,rotation=-5,pads=[dict(uuid=r,net='sense')]) for r in pair}
    before = dict(tracks=tracks,footprints=pads)
    report = dict(complete=True, roles=roles,owned_ids=list(tracks),
                  terminals={r:['rows','sense'] for r in pair},frame_pads={u:pair for u in rows})
    field = capture(before, report)
    return before,field,set(rows)


def test_bank_keeps_all_straights_and_tracks_tilted_pad_rays_after_replacement():
    before,field,rows = scene()
    tracks = before['tracks']
    assert not list(bank_approaches(field,tracks,rows-{'r1'}))
    broken = deepcopy(tracks)
    broken['rail10']['layer']=0
    assert not list(bank_approaches(field,broken,rows))
    _,m,rails = max(bank_approaches(field,tracks,rows), key=lambda x:x[0])
    assert len(rails)==3 and m['new'][1][1]==m['new'][2][1]
    add = chain('n','sense',m['new'])
    after = deepcopy(before)
    after['tracks'] = {**{k:v for k,v in tracks.items() if k not in rows},**add}
    def apply(changes):
        return replace_field(before,after,field,removed=rows,generated_ids=rows,
                             protected_ids=set(),new_roles={k:'row_link' for k in add},
                             row_transitions=changes)
    transition = (m['ids'],list(add))
    updated = apply([transition])
    assert updated['frame_pads']=={'n0':['D7','D9'],'n2':['D7','D9']}
    validate(after,updated)
    assert set(field['frame_pads'])==rows
    for invalid in [[],[transition]*2,[(m['ids'],['n0','n1','n1'])]]:
        with pytest.raises(ValueError):
            apply(invalid)
    after['tracks']['n2']['end']=point(15,-6,5)
    with pytest.raises(ValueError):
        apply([transition])


def test_rgb_companion_preserves_lands_and_follows_bank():
    before,field,rows = scene()
    _,row,_ = max(bank_approaches(field,before['tracks'],rows), key=lambda x:x[0])
    route = [point(x,y,5) for x,y in [(2,-1),(7,-1),(7,-.85),(7.2,-.65)]]
    link = dict(net='lamp', layer=2, path=route, ids=['u','v','w'], width=150000)
    choices = list(companions(row,[link]))
    assert choices
    for m in choices:
        assert m['new'][::2]==[route[0],route[-1]]
        assert any(p[1]==q[1] and dist(p,q)>2*MM for p,q in zip(m['new'],m['new'][1:]))


def test_bridge_cannot_steal_a_long_contact_or_a_whole_short_one():
    m = dict(net='signal', path=[point(0,0),point(12,0)], via_bridge=True)
    for length in (1,8):
        other = [('rail',point(0,.5),point(length,.5))]
        assert not preserves_pairs([dict(m,new=[point(.5,0),point(12,0)])],other)
    # Allowed only at a short via launch where the rest stays parallel.
    other = [('rail',point(0,.5),point(4,.5))]
    assert preserves_pairs([dict(m,new=[point(.5,0),point(12,0)])],other)
    assert not preserves_pairs([dict(m,new=[point(1.2,0),point(12,0)])],other)


def test_short_oblique_pair_requires_a_complete_intervening_rail():
    move = dict(net='left',path=[point(0,-5),point(6,-5)],new=[point(0,0),point(6,0)])
    peer = [('right',point(1,2.4),point(4,2.9))]
    assert not preserves_pairs([move],peer)
    for y,x in [(-1,6),(1,3),(4,6)]:
        assert not preserves_pairs([move],peer,separators=[(point(0,y),point(x,y))])
    assert preserves_pairs([move],peer,separators=[(point(0,1),point(6,1))])
