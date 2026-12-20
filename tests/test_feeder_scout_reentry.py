import ast,copy,json,sys,time,shutil
from pathlib import Path
from types import SimpleNamespace
tree=ast.parse((Path(__file__).resolve().parents[1]/'smilepcb/stm32/generate.py').read_text())
pipeline=next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='_pipeline')
loop=next(n for n in pipeline.body if isinstance(n,ast.For) and isinstance(n.iter,ast.Call) and ast.unparse(n.iter.func)=='_placement_passes')
functions=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('_prefer_front','_deferred_request','_placement_passes','_next_core_grid_phase')]
src=compile(ast.fix_missing_locations(ast.Module(body=functions+[loop],type_ignores=[])),'scout-integration','exec')
def test_completed_replay_keeps_both_rejected_project_receipts(tmp_path):
    inputs=tmp_path/'inputs'
    inputs.mkdir()
    for name in ('layout.kle.json','keyboard.json'):(inputs/name).write_text('[]')
    observed=[]
    def worker(script,request,log,**kwargs):
        observed.append(copy.deepcopy(request))
        active=len(observed)==3
        assert Path(request['project']).parent.name=='placement-'+str(len(observed)-1)
        if active:
            assert request['scout_seconds']==0 and not request['has_next_pose']
            assert request['excluded_core_poses']==[]
            assert request['field_first'] and request['budget_s']<600
        return dict(status='placed' if active else 'access-rejected',core_face='F.Cu' if request['mirror_core'] else 'B.Cu',
            core_pose=dict(origin_nm=[10,20],rotation_deg=90),elapsed_s=1,generation_profile='dsn-process-v2',
            ordered_controller=dict(matrix=dict(repair_scope='deferred_multi_feeder_repair',pending_matrix={'a':1,'b':1})))
    scope=dict(swapped=False,resume={},grid_phase={False:0,True:0},deferred=[],deepcopy=copy.deepcopy,shutil=shutil,
         args=SimpleNamespace(placement_attempts=2,placement_budget_s=600,routing_candidates=1,native_staged=True,search_lookahead=True,field_first=True,
              preserve_core_routing=False,optimize_matrix_gpio=True,joint_controller=False,joint_board=False,
              process_profile='fr4-2l-1oz-0p5-0p2',routing_quality='turns'),
         out=tmp_path,inputs=inputs,core_file=tmp_path/'core',fixture='fixture',normalized='normalized',
         create_libraries=lambda project:None,digest=lambda path:'host-core-fixture',
         time=time,json=json,sys=sys,worker=worker,scripts=tmp_path,
         STAGED_GENERATION_PROFILE='dsn-process-v2',raw_cfg={},module_project=None,prepared_core=None,accepted=None,rejected={False:[],True:[]},attempts=[],routed=[],base_angle=None,started=time.monotonic())
    exec(src,scope)
    attempts=json.loads((tmp_path/'placement-attempts.json').read_text())
    assert len(attempts)==3 and attempts[-1]['repair_replay_of']==0
    assert scope['accepted']==tmp_path/'placement-2'
    for i,rec in enumerate(attempts):
        project=tmp_path/('placement-'+str(rec['index']))
        assert i==rec['index'] and json.loads((project/'placement.json').read_text())['status']==rec['status']
