import json,sys,time
from pathlib import Path
from smilepcb.native_worker import p,snapshot
from smilepcb.keyboard_routing.matrix_polish import polish_matrix,prune_matrix_contacts
from smilepcb.keyboard_routing.generation import generation_profile
out=Path(sys.argv[1]);out.mkdir(parents=True,exist_ok=True);result={}
for case in ('jog','interior','expired','contact'):
 b=p.BOARD();b.SetCopperLayerCount(2);r=b.GetDesignSettings();r.m_MinClearance=150000;r.m_TrackMinWidth=150000
 for n in ('signal','power'):b.Add(p.NETINFO_ITEM(b,n))
 for a,z in zip([(0,0),(20000000,0),(20000000,15000000),(0,15000000)],[(20000000,0),(20000000,15000000),(0,15000000),(0,0)]):
  e=p.PCB_SHAPE(b);e.SetShape(p.SHAPE_T_SEGMENT);e.SetLayer(p.Edge_Cuts);e.SetStart(p.VECTOR2I(*a));e.SetEnd(p.VECTOR2I(*z));e.SetWidth(50000);b.Add(e)
 for i,xy in enumerate([(2000000,5000000),(12000000,5000000)]+([(7000000,7000000)] if case=='interior' else [])):
  f=p.FOOTPRINT(b);f.SetReference('terminal'+str(i));b.Add(f);d=p.PAD(f);d.SetNumber('1');d.SetPosition(p.VECTOR2I(*xy));d.SetSize(p.VECTOR2I(500000,500000));d.SetAttribute(p.PAD_ATTRIB_SMD);d.SetShape(p.PAD_SHAPE_RECT);ls=p.LSET();ls.AddLayer(p.F_Cu);d.SetLayerSet(ls);d.SetNet(b.FindNet('signal'));f.Add(d)
 path=[(2000000,5000000),(4000000,5000000),(6000000,7000000),(8000000,7000000),(10000000,5000000),(12000000,5000000)]
 for a,z in zip(path,path[1:]):
  t=p.PCB_TRACK(b);t.SetNet(b.FindNet('signal'));t.SetLayer(p.F_Cu);t.SetWidth(150000);t.SetStart(p.VECTOR2I(*a));t.SetEnd(p.VECTOR2I(*z));b.Add(t)
 if case=='contact':
  t=p.PCB_TRACK(b);t.SetNet(b.FindNet('signal'));t.SetLayer(p.F_Cu);t.SetWidth(150000);t.SetStart(p.VECTOR2I(2000000,5000000));t.SetEnd(p.VECTOR2I(2100000,5100000));b.Add(t)
 fixed=p.PCB_TRACK(b);fixed.SetNet(b.FindNet('power'));fixed.SetLayer(p.B_Cu);fixed.SetWidth(300000);fixed.SetStart(p.VECTOR2I(1000000,1000000));fixed.SetEnd(p.VECTOR2I(10000000,1000000));fixed.SetLocked(True);b.Add(fixed);uid=fixed.m_Uuid.AsString();before=snapshot(b)
 with generation_profile('dsn-safe-v1'):report=polish_matrix(b,protected_ids={uid},eligible_nets={'signal'},deadline=time.monotonic()-1 if case=='expired' else time.monotonic()+12)
 if case=='contact':report['contacts']=prune_matrix_contacts(b,protected_ids={uid},eligible_nets={'signal'},deadline=time.monotonic()+10)
 after=snapshot(b);result[case]={'report':report,'unchanged':before==after,'fixed_exact':after['tracks'][uid]==before['tracks'][uid],'footprints_exact':before['footprints']==after['footprints'],'track_count_before':len(before['tracks']),'track_count_after':len(after['tracks'])}
 p.SaveBoard(str(out/(case+'.kicad_pcb')),b)

# Compare fresh and shared native obstacles after a replacement and rollback.
from smilepcb.keyboard_routing.local_router import LocalRouter, vec
from smilepcb.keyboard_routing.matrix_polish import _fixed_router, _with_live_segments


def check_scene():
    items = {t.m_Uuid.AsString(): t for t in b.GetTracks()}
    original = next(t for t in items.values() if t.GetNetname() == 'signal')
    key = original.m_Uuid.AsString()
    a, z = original.GetStart(), original.GetEnd()
    width = original.GetWidth()
    work = [dict(ids=[key], width=width)]
    deadline = time.monotonic() + 10
    assert _fixed_router(b, work, [object()], deadline, (), items) is None
    assert _fixed_router(b, work, [], deadline, ['deferred'], items) is None
    assert _fixed_router(b, work + [dict(width=width+1)], [], deadline, (), items) is None
    fixed = _fixed_router(b, work, [], deadline, (), items)
    base = fixed[0]
    saved = original.Duplicate()
    saved.SetUuid(p.KIID(key))
    replacement = [(5_000_000, 11_000_000), (8_000_000, 11_000_000)]

    def compare():
        tracks = {t.m_Uuid.AsString(): t for t in b.GetTracks()}
        branch = _with_live_segments(fixed, tracks, deadline)
        fresh = LocalRouter(b, compact=True, track_width_nm=width, deadline=deadline)
        assert branch.minimum_clearance == fresh.minimum_clearance
        assert branch.net_clearances == fresh.net_clearances
        def segments(router):
            return sorted((t['net'],t['layer'],t['start'],t['end'],t['width'])
                          for t in router.indexed_segments())
        assert segments(branch) == segments(fresh)
        def obstacles(router):
            return {(layer, cell): sorted((uid,net,gap) for uid,_,net,gap in bucket)
                    for layer, cells in router.buckets.items() for cell, bucket in cells.items()}
        assert obstacles(branch) == obstacles(fresh)
        for probe in (p.SHAPE_SEGMENT(a,z,width), p.SHAPE_SEGMENT(*map(vec,replacement),width)):
            for layer in (p.F_Cu, p.B_Cu):
                assert set(branch.collisions(probe,layer,'power')) == set(fresh.collisions(probe,layer,'power'))
        return branch

    compare()
    b.Delete(original)
    branch = compare()
    branch.add_path(replacement, p.F_Cu, 'signal')
    assert not base.added
    assert branch.added
    compare()
    for track in list(b.GetTracks()):
        if track.m_Uuid.AsString() in branch.added:
            b.Delete(track)
    b.Add(saved)
    compare()


with generation_profile('dsn-process-v2'):
    check_scene()
result['matched_fresh_after_rollback'] = True

def check_boundary_turns():
    from smilepcb.keyboard_routing.bundle_polish import _joins_clear
    board = p.BOARD()
    board.Add(p.NETINFO_ITEM(board, 'lane'))
    def line(x):
        t = p.PCB_TRACK(board)
        t.SetNet(board.FindNet('lane'))
        t.SetLayer(p.B_Cu)
        t.SetStart(p.VECTOR2I(0, 0))
        t.SetEnd(p.VECTOR2I(x, 0))
        board.Add(t)
        return t
    kept = line(3000000)
    old = [(-1000000, -2000000), (-1000000, -1000000), (0, 0)]
    square = [(-1000000, -2000000), (0, -1000000), (0, 0)]
    def allowed(path, original, items=(kept,)):
        return _joins_clear(board, path, p.B_Cu, 'lane', (), items=items, incumbent=original)
    assert not allowed(square, old)
    assert not allowed(square[::-1], old[::-1])
    assert allowed(old, square)
    assert allowed(square, square)
    kink = [(0, -3000000), (-1000000, -2000000), (0, -1000000), (0, 0)]
    assert allowed([(0, -3000000), (0, 0)], kink)
    kink = [(0, -3000000), (0, -2000000), (-1000000, -1000000), (0, 0)]
    assert allowed([(0, -3000000), (0, 0)], kink)
    assert allowed(square, old, (kept, line(-3000000)))
    assert not allowed([(1000000, -1000000), (0, 0)], old)

check_boundary_turns()
result['checked_boundary_turns'] = True
(out/'report.json').write_text(json.dumps(result,indent=2))
