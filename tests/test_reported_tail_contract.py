"""DRC cleanup may retire owned prerequisites, never mutate a field spine."""
from copy import deepcopy
import pytest
from smilepcb.keyboard_routing.reported_tail_contract import retire_prerequisites,require_exact_tail_delta


def findings(uid='tail'):
 return [{'type':'track_dangling','severity':'warning','items':[{'uuid':uid}]}]


def contract():
 return {'schema':1,'roles':{'spine':'column_trunk'},'tracks':{'spine':{'net':'c'}},
  'prerequisite_tracks':{'tail':{'net':'power'},'fixed':{'net':'other'}},'terminals':{'pad':['columns','c']}}


def matrix_access_contract(role='row_access'):
 access={'class':'PCB_TRACK','net':'signal','locked':False}
 return {'schema':1,'scope':'matrix-with-controller',
  'roles':{'spine':'column_trunk','access':role,'peer':role},
  'tracks':{'spine':{'class':'PCB_TRACK','net':'column','locked':False},
   'access':access,'peer':access.copy()},
  'prerequisite_tracks':{'tail':{'class':'PCB_TRACK','net':'power','locked':False}},
  'terminals':{'pad':['columns','column'],'pin':[role.split('_')[0]+'s','signal']}}


def test_only_reported_generated_prerequisite_is_retired():
 old=contract();result=retire_prerequisites(old,findings(),generated_ids={'tail'},protected_ids=set())
 expected=deepcopy(old);del expected['prerequisite_tracks']['tail']
 assert result==expected and 'tail' in old['prerequisite_tracks']


@pytest.mark.parametrize('uid,generated,protected',[('spine',{'spine'},set()),('tail',set(),set()),('tail',{'tail'},{'tail'})])
def test_matrix_roles_unknown_and_hard_protection_remain_immutable(uid,generated,protected):
 with pytest.raises(ValueError):retire_prerequisites(contract(),findings(uid),generated_ids=generated,protected_ids=protected)


def test_non_prerequisite_generated_tail_needs_no_receipt_change():
 old=contract()
 assert retire_prerequisites(old,findings('later'),generated_ids={'later'},protected_ids=set())==old


@pytest.mark.parametrize('role',['row_access','column_access'])
def test_matrix_scope_can_retire_access_with_prerequisite_and_preserves_input(role):
 old=matrix_access_contract(role);result=retire_prerequisites(
  old,findings('tail')+findings('access'),generated_ids={'tail','access'},protected_ids=set())
 expected=deepcopy(old)
 del expected['prerequisite_tracks']['tail']
 del expected['roles']['access'];del expected['tracks']['access']
 assert result==expected
 assert old['prerequisite_tracks'].get('tail') is not None and 'access' in old['roles']


@pytest.mark.parametrize('case',['scope','protected','not_generated','last_chain_track',
 'via','locked','trunk'])
def test_matrix_access_retirement_rejects_out_of_contract_tracks(case):
 old=matrix_access_contract();uid='access';generated={'access'};protected=set()
 if case=='scope':old['scope']='key-field'
 elif case=='protected':protected.add(uid)
 elif case=='not_generated':generated.clear()
 elif case=='last_chain_track':old['tracks']['peer']['net']='other'
 elif case=='via':old['tracks']['access']['class']='PCB_VIA'
 elif case=='locked':old['tracks']['access']['locked']=True
 elif case=='trunk':old['roles']['access']='row_trunk'
 with pytest.raises(ValueError):
  retire_prerequisites(old,findings(uid),generated_ids=generated,protected_ids=protected)


def test_any_extra_copper_delta_is_rejected():
 before={'tracks':{'tail':{'locked':False},'fixed':{'locked':False}},'footprints':{'pads':'exact'}}
 after=deepcopy(before);del after['tracks']['tail'];require_exact_tail_delta(before,after,{'tail'})
 for kind in ('added','changed','pad','locked'):
  a=deepcopy(after);b=deepcopy(before)
  if kind=='added':a['tracks']['extra']={}
  elif kind=='changed':a['tracks']['fixed']['locked']=True
  elif kind=='pad':a['footprints']={}
  else:b['tracks']['tail']['locked']=True
  with pytest.raises(ValueError):require_exact_tail_delta(b,a,{'tail'})


def junction(reverse=False):
    old=matrix_access_contract('column_access')
    tracks=old['tracks']
    old['footprints']={}
    ends=[[0,4000000],[4000000,0]]
    if reverse:ends.reverse()
    tracks['access'].update(start=ends[0],end=ends[1],layer=0,width=150000)
    tracks['peer'].update(start=[-1000000,4000000],end=[0,4000000],layer=0,width=150000)
    for i in [1,3]:
        key='fork'+str(i)
        old['roles'][key]='column_access'
        tracks[key]=dict(tracks['peer'],start=[1000000*i,1000000*(4-i)],end=[1000000*i,4400000])
    return old


@pytest.mark.parametrize('reverse',[False,True])
def test_reported_access_only_shortens_to_last_exact_junction(reverse):
    from smilepcb.keyboard_routing.reported_tail_contract import trimmed_bindings
    old=junction(reverse)
    result=retire_prerequisites(old,findings('access'),generated_ids={'access'},protected_ids=set())
    key='start' if reverse else 'end'
    expected=deepcopy(old)
    expected['tracks']['access'][key]=[3000000,1000000]
    assert result==expected
    raw={'access':{'net':'signal','shape':['segment',[key,4,0],['layer','F.Cu']]}}
    delta=trimmed_bindings(raw,old,result,{'access'})
    assert delta['access']['shape'][1]==[key,3,1]
    require_exact_tail_delta(old,result,{'access'},trims={'access':expected['tracks']['access']})
    for field,value in [('width',200000),(key,[2000000,2000000]),('layer',2)]:
        bad=deepcopy(result)
        bad['tracks']['access'][field]=value
        with pytest.raises(ValueError):
            require_exact_tail_delta(old,bad,{'access'},trims={'access':expected['tracks']['access']})


@pytest.mark.parametrize('change',[{'net':'other'},{'layer':2},{'start':[3000001,1000000]}])
def test_trim_ignores_nearby_or_unrelated_branch(change):
    old=junction()
    old['tracks']['fork3'].update(change)
    result=retire_prerequisites(old,findings('access'),generated_ids={'access'},protected_ids=set())
    assert result['tracks']['access']['end']==[1000000,3000000]
