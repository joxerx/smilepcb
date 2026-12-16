import json

import pytest

from smilepcb.stm32.route import route_signal_phases


@pytest.mark.parametrize('outcome', ['closed','empty','gap','disabled','failed'])
def test_fine_pass_can_only_be_omitted_after_real_phase_proof(tmp_path,outcome):
    events=[]
    def call(op,tag,**kw):
        events.append(tag)
        if op=='verify':
            pending={'plane':12}
            if outcome=='gap' and 'rgb-1' not in events:
                pending['link']=1
            return dict(pad_groups_missing=pending)
        if tag=='rgb-0' and outcome!='disabled':
            assert kw['next_grid_nm']==125000
        else:
            assert 'next_grid_nm' not in kw
        attempts=[] if outcome in ('empty','gap') else [dict(connected=outcome!='failed')]
        return dict(graph=dict(attempts=attempts))
    proof=route_signal_phases([('rows',['row']),('rgb',['link'])],call,tmp_path,175000,
                              adaptive=outcome!='disabled')
    assert ('rgb-1' in events)==(outcome in ('disabled','gap','failed'))
    assert proof['pad_groups_missing']=={'plane':12}
    if outcome=='disabled':
        assert events==['rgb-0','rgb-1','rgb-connectivity','preplane-connectivity']
    else:
        assert events[-1]=='rgb-connectivity'
        assert json.loads((tmp_path/'preplane-connectivity.json').read_text())==proof


def test_final_proof_comes_from_last_routed_phase(tmp_path):
    def call(op,tag,**kw):
        if op=='components':
            return dict(graph=dict(attempts=[]))
        return dict(tag=tag,pad_groups_missing={})
    proof=route_signal_phases([('control',['power']),('columns',['c']),('rgb',['led'])],
                              call,tmp_path,150000,adaptive=True)
    assert proof['tag']=='rgb-connectivity'
    assert route_signal_phases([],call,tmp_path,150000,adaptive=True)['tag']=='preplane-connectivity'
