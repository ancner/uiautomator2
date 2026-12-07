import threading
import time
from unittest.mock import Mock, patch
import pytest
from phoneflow.graph import execute_graph, Cancelled
from phoneflow.phone import Phone
from phoneflow.web import Studio


def loop_graph(initial='yes',updated='no'):
    nodes=[dict(id='s',type='start'),dict(id='v',type='set_variable',params={'output':'flag','value':initial}),dict(id='w',type='while',params={'left':'${flag}','operator':'equals','right':'yes','interval':.05}),dict(id='b',type='set_variable',params={'output':'flag','value':updated}),dict(id='e',type='end')]
    return dict(version=1,name='条件循环测试',nodes=nodes,edges=[dict(source=s,target=t,port=p) for s,p,t in [('s','next','v'),('v','next','w'),('w','body','b'),('b','next','w'),('w','done','e')]])


@pytest.mark.parametrize('simulate',[False,True])
def test_loop_exits_after_body_updates_variable(tmp_path,simulate):
    events=[]
    result=execute_graph(loop_graph(),Phone(None,'p',tmp_path),threading.Event(),events.append,simulate=simulate)
    assert result['flag']=='no'
    assert len([e for e in events if e['node']=='b' and e['status']=='passed'])==1
    events=[]
    execute_graph(loop_graph(initial='no'),Phone(None,'p',tmp_path),threading.Event(),events.append,simulate=simulate)
    assert not any(e['node']=='b' for e in events)


def test_unlimited_loop_passes_old_step_limit_and_stops(tmp_path):
    class FastStop(threading.Event):
        def wait(self,timeout=None):return self.is_set()
    stop=FastStop();last=[]
    def emit(e):
        if e['index']>10005: last.append(e['index']);stop.set()
    with pytest.raises(Cancelled):execute_graph(loop_graph(updated='yes'),Phone(None,'p',tmp_path),stop,emit)
    assert last and last[-1]>10000


def test_device_free_mode_runs_http_but_never_connects_phone(tmp_path):
    studio=Studio(tmp_path,connector=Mock(side_effect=AssertionError('must not connect')))
    graph=dict(version=1,name='test',nodes=[dict(id='s',type='start'),dict(id='h',type='http_request',params={'url':'http://localhost/test'}),dict(id='c',type='click',params={'selector':{'text':'target'}}),dict(id='e',type='end')],edges=[dict(source=s,target=t,port='next') for s,t in [('s','h'),('h','c'),('c','e')]])
    saved=studio.save_flow({'graph':graph})
    with patch('phoneflow.web.discover',side_effect=AssertionError('must not discover')),patch('phoneflow.graph.http_request',return_value={'status':200,'json':{'ok':True}}) as request:
        job=studio.start({'flow_id':saved['id'],'device_test':True})
        deadline=time.monotonic()+5
        while studio.snapshot(job['id'])['status']=='running' and time.monotonic()<deadline:time.sleep(.02)
        result=studio.snapshot(job['id'])
        assert result['status']=='passed'
        request.assert_called_once()
        assert any(e.get('result')=='模拟结果（未操作手机）' for e in result['events'])
        studio.connector.assert_not_called()


def test_mode_conflicts_rejected(tmp_path):
    studio=Studio(tmp_path);saved=studio.save_flow({'graph':loop_graph()})
    with pytest.raises(ValueError,match='执行模式'):studio.start({'flow_id':saved['id'],'simulate':True,'device_test':True})
