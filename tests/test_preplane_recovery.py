"""Exercise the production routing caller with native workers isolated."""
import json
import sys
import time
from pathlib import Path
import pytest
from smilepcb.stm32 import route
from smilepcb.keyboard_routing import generated_provenance as gp
from test_generated_provenance import setup_board,write_board,U,G,N


def proof(gaps):
    return {'pad_group_gaps':gaps,'pad_groups_missing':{'SIG':1} if gaps else {}}


def test_preplane_stall_uses_latest_owned_copper_and_preserves_hard_ids(tmp_path):
    project=tmp_path/'project';project.mkdir();board=setup_board(project);(project/'.smilepcb-field.json').write_text('{}')
    events=[]
    def native(script,request,log,**kwargs):
        events.append(request['operation'])
        path=Path(request['board'])
        if request['operation']=='complete':return {'accepted':False,**proof(1)}
        if request['operation']=='joint_repair':
            assert request['generated_ids']==[G]
            assert request['protected_ids']==[U]
            assert not gp.has_zones(path)
            write_board(path,[U,N]);return {'accepted':True,**proof(0)}
        return proof(0)
    def call(operation,tag=None,**kwargs):
        path=kwargs.pop('board_override',board)
        return gp.tracked_worker(native,'bridge',dict(operation=operation,board=str(path),**kwargs),tmp_path/'log')
    result=route.recover_preplane_signals(project,tmp_path/'attempts',proof(1),call,
        plane_nets=['GND'],deadline=time.perf_counter()+200,protected_ids=[U])
    assert result['pad_group_gaps']==0 and gp.generated_ids(board)==[N]
    assert events==['complete','joint_repair','verify']


@pytest.mark.parametrize("budget,retry", [(300,True),(120,False)])
def test_plane_conflict_protects_component_for_one_transaction_only(tmp_path,budget,retry):
    project=tmp_path/'project'
    project.mkdir()
    setup_board(project)
    (project/'.smilepcb-field.json').write_text('{}')
    events=[]
    def call(operation,tag=None,**kwargs):
        events.append(operation)
        if kwargs.get('retry_preplane'):
            assert operation=='complete' and len(events)==2
            assert set(kwargs['protected_ids'])=={U,G}
            assert kwargs['generated_ids']==[G]
        else:
            assert kwargs['protected_ids']==[U]
        return dict(accepted=False, old_pad_partitions_preserved=False,
                    retry_protected_ids=[G], **proof(1))
    out=route.recover_preplane_signals(project,tmp_path/'attempts',proof(1),call,
        plane_nets=['GND'],deadline=time.perf_counter()+budget,protected_ids=[U])
    assert events==['complete']*(1+int(retry))+['joint_repair']
    assert out==proof(1)


def test_no_joint_attempt_for_filled_or_plane_only_input(tmp_path):
    board=setup_board(tmp_path);write_board(board,[U,G],zones=True)
    result=route.recover_preplane_signals(tmp_path,tmp_path/'attempts',proof(1),lambda *a,**k:pytest.fail('filled board entered preplane recovery'),plane_nets=['GND'],deadline=time.perf_counter()+200)
    assert result==proof(1)
    write_board(board,[U,G])
    plane={'pad_group_gaps':1,'pad_groups_missing':{'GND':2}}
    assert route.recover_preplane_signals(tmp_path,tmp_path/'attempts',plane,lambda *a,**k:pytest.fail('plane-only attempted signal repair'),plane_nets=['GND'],deadline=time.perf_counter()+200)==plane


def test_cold_route_invokes_joint_before_first_plane_fill(tmp_path,monkeypatch):
    source=tmp_path/'placed'/'trial'/'project';source.mkdir(parents=True);setup_board(source)
    (source/'.smilepcb-field.json').write_text('{}')
    (source/'.smilepcb-keyboard.json').write_text(json.dumps({'plane_nets':['GND'],'layout':{'rgb_order':[1]}}))
    (source/'keyboard.kicad_pro').write_text(json.dumps({'board':{'design_settings':{'rules':{'min_track_width':0.15}}}}))
    from smilepcb import lab_tools
    events=[];closed=False
    def worker(script,request,log,**kwargs):
        nonlocal closed
        operation=request['operation'];events.append(operation)
        if operation=='joint_repair':
            assert 'planes' not in events
            assert request['generated_ids']==[G] and request['protected_ids']==[U]
            write_board(Path(request['board']),[U,N]);closed=True
        return {'accepted':operation!='complete','generation_profile':route.PROFILE,
            'field_generation_profile':route.PROFILE,'scope':'matrix-with-controller',
            'controller_connected':True,**proof(0 if closed else 1)}
    monkeypatch.setattr(route.subprocess,'run',lambda *a,**k:pytest.fail('unexpected global fallback'))
    monkeypatch.setattr(route,'workspace',lambda:tmp_path)
    monkeypatch.setattr(route,'load_tools',lambda p:{})
    monkeypatch.setattr(route,'configure_kicad',lambda *a:None)
    monkeypatch.setattr(route,'ordered_nets',lambda cfg:[('rgb',['SIG'])])
    monkeypatch.setattr(route,'write_manifest',lambda *a,**k:{})
    monkeypatch.setattr(lab_tools,'worker',worker)
    monkeypatch.setattr(lab_tools,'rule_checks',lambda *a,**k:{'erc':{'severity':{}},'drc':{'severity':{},'schematic_parity':[]}})
    monkeypatch.setattr(sys,'argv',['route.py','tools','routed','placed','trial'])
    route.main()
    result=json.loads((tmp_path/'routed'/'result.json').read_text())
    assert result['independent']['pad_group_gaps']==0
    assert events.index('complete')<events.index('joint_repair')<events.index('planes')
    assert gp.generated_ids(tmp_path/'routed'/'project'/'keyboard.kicad_pcb')==[N]

def test_lookahead_promotes_positive_ledger_with_final_board(tmp_path,monkeypatch):
    from smilepcb.keyboard_lookahead import run_lookahead
    from smilepcb import lab_tools
    project=tmp_path/'project';project.mkdir();board=setup_board(project)
    (project/'.smilepcb-keyboard.json').write_text(json.dumps({'plane_nets':[]}))
    (project/'.smilepcb-field.json').write_text('same field')
    out=tmp_path/'out';out.mkdir()
    def worker(script,request,log,**kwargs):
        result={'generation_profile':request['generation_profile']}
        if request['operation']=='provisional':
            assert U in request['protected_ids']
            write_board(Path(request['board']),[U,N])
            return {**result,'provisional_only':True,'accepted_final':False,'saved_trial':True,
                'before':{'SIG':1},'after':{}}
        if request['operation']=='final_frame':
            return {**result,'original_frame_preserved':True,'original_pad_partitions_preserved':True}
        return {**result,**proof(0)}
    clean={'exit_code':0,'severity':{},'schematic_parity':0,'unconnected_items':0,'types':{}}
    monkeypatch.setattr(lab_tools,'worker',worker)
    monkeypatch.setattr(lab_tools,'rule_checks',lambda *a,**k:{'erc':clean,'drc':clean})
    result=run_lookahead(project,out,proof(1),[],time.perf_counter()+600,lambda *a:None)
    assert result['pad_group_gaps']==0 and gp.generated_ids(board)==[N]
    assert (project/'.smilepcb-field.json').read_text()=='same field'


@pytest.mark.parametrize('outcome',['joined','split','unproven','timeout','rerouted','stalled'])
def test_last_link_needs_joint_physical_proof_on_a_copy(tmp_path, outcome):
    project=tmp_path/'project'
    project.mkdir()
    board=setup_board(project)
    write_board(board,[U,G],zones=True)
    original=board.read_bytes()
    missing={'pad_group_gaps':2,'pad_groups_missing':{'data':1,'return':1}}
    events=[]
    def call(op, *, board_override, **kw):
        assert board_override != board and board.read_bytes()==original
        events.append(op)
        if op=='complete':
            assert kw['protected_ids']==[U] and kw['strategy']=='route'
            write_board(board_override,[U,G,N],zones=True)
            if outcome=='timeout':raise TimeoutError()
            return dict(accepted=outcome!='stalled',pad_group_gaps=0,
                        old_pad_partitions_preserved=outcome!='unproven',
                        removed_source_ids=[G] if outcome=='rerouted' else [])
        assert op=='verify'
        return missing if outcome=='split' else proof(0)
    result=route.finish_last_link(project,tmp_path,missing,call,rgb=['data'],planes=['return'],protected=[U])
    assert result==(proof(0) if outcome=='joined' else missing)
    assert (board.read_bytes()!=original)==(outcome=='joined')
    assert events==(['complete','verify'] if outcome in ('joined','split') else ['complete'])


@pytest.mark.parametrize('missing',[{}, {'return':1}, {'power':1}, {'data':2},
                        {'data':1,'unknown':1}, {'data':1,'return':2}])
def test_last_link_never_restarts_completed_or_unrelated_paths(tmp_path,missing):
    proof0={'pad_group_gaps':sum(missing.values()),'pad_groups_missing':missing}
    assert route.finish_last_link(tmp_path,tmp_path,proof0,lambda *a,**k:pytest.fail('unexpected worker'),
                                  rgb=['data'],planes=['return'],protected=[])==proof0


@pytest.mark.parametrize('removed,accept',[(['rail','plane'],True),(['reserved'],False),(['bus'],False)])
def test_last_link_protects_every_signal_on_supply_retry(tmp_path,monkeypatch,removed,accept):
    project=tmp_path/'project'
    project.mkdir()
    board=setup_board(project)
    write_board(board,[U,G],zones=True)
    original=board.read_bytes()
    missing=proof(1)
    cfg={'parts':[{'region':'rgb','nets':{'1':'+light','2':'SIG','3':'plane'}},
                  {'region':'controller','nets':{'1':'+core'}}]}
    rails=route.rgb_power_nets(cfg)
    assert rails=={'+light'}
    bindings={'plane':'plane','bus':'debug','rail':'+light','core':'+core','reserved':'+light'}
    monkeypatch.setattr(route,'inventory',lambda _: {uid:{'net':net} for uid,net in bindings.items()})
    calls=[]
    def call(op, *, board_override, **kw):
        assert board.read_bytes()==original
        if op=='verify':return proof(0)
        calls.append(kw['strategy'])
        assert board_override.read_bytes()==original
        write_board(board_override,[U,G,N],zones=True)
        if kw['strategy']=='route':return {'accepted':False}
        assert set(kw['protected_ids'])=={'bus','core','reserved'}
        return dict(accepted=True,pad_group_gaps=0,old_pad_partitions_preserved=True,
                    removed_source_ids=removed)
    r=route.finish_last_link(project,tmp_path,missing,call,rgb=['SIG'],planes=['plane'],
                             protected=['reserved'],power=rails)
    assert calls==['route','signal_negotiate']
    assert (r==proof(0))==accept and (board.read_bytes()!=original)==accept


def test_rgb_retry_runs_only_for_missing_data_links():
    calls=[]
    def call(op,tag,**kw):
        calls.append((op,kw))
        return dict(connections=1)
    assert not route.retry_rgb_links(proof(0), call, ['sig'])
    assert not route.retry_rgb_links(proof(1), call, ['sig'])
    assert not calls
    assert route.retry_rgb_links({'pad_groups_missing':{'sig':1,'plane':2}},call,['sig','done'])
    assert len(calls)==1 and calls[0][0]=='components'
    opts=calls[0][1]
    assert opts['include_nets']==['sig'] and opts['reserve_reverse']
    assert opts['grid_step_nm']==250000 and opts['completion_search']


def test_after_rgb_retry_final_plane_bridge_only_allows_new_copper(tmp_path):
    project=tmp_path/'project'
    project.mkdir()
    board=setup_board(project)
    write_board(board,[U,G],zones=True)
    missing={'pad_group_gaps':1,'pad_groups_missing':{'return':1}}
    events=[]
    def call(op, *, board_override, **kw):
        events.append(op)
        if op=='complete':
            assert kw['strategy']=='route' and board_override!=board
            write_board(board_override,[U,G,N],zones=True)
            return dict(accepted=True,pad_group_gaps=0,old_pad_partitions_preserved=True,
                        removed_source_ids=[])
        return proof(0)
    assert route.finish_last_link(project,tmp_path,missing,call,rgb=['sig'],planes=['return'],
             protected=[U],power=['rail'],after_rgb_retry=True)==proof(0)
    assert events==['complete','verify']
