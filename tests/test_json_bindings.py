import threading
import pytest
from phoneflow.graph import execute_graph, validate_graph
from phoneflow.phone import Phone
from phoneflow.data_actions import validate_bindings


def flow(bindings):
    return dict(version=1,nodes=[dict(id='s',type='start'),dict(id='j',type='json_parse',params=dict(source='{"data":{"id":42,"name":"小王","enabled":false,"value":null},"a.b":[1,2]}',output='payload',bindings=bindings)),dict(id='l',type='log',params={'value':'${uid}:${name}'}),dict(id='e',type='end')],edges=[dict(source='s',target='j',port='next'),dict(source='j',target='l',port='next'),dict(source='l',target='e',port='next')])


def test_multiple_variables_keep_types_and_are_available_downstream(tmp_path):
    bindings=[dict(name=n,path=p) for n,p in [('uid','data.id'),('name','data.name'),('enabled','data.enabled'),('nothing','data.value'),('list','/a.b'),('whole','')]]
    events=[]
    result=execute_graph(flow(bindings),Phone(None,'p',tmp_path),threading.Event(),events.append,simulate=True)
    assert result['uid']==42 and result['name']=='小王' and result['enabled'] is False and result['nothing'] is None
    assert result['list']==[1,2] and result['whole']==result['payload']
    assert any(e.get('result')=='42:小王' for e in events)


@pytest.mark.parametrize('bindings',[[{'name':'payload','path':'data'}],[{'name':'serial','path':''}],[{'name':'bad name','path':''}],[{'name':'a','path':''},{'name':'a','path':'data'}],{},[{'name':'a','path':1}]])
def test_reject_invalid_bindings(bindings):
    with pytest.raises(ValueError):validate_graph(flow(bindings))


def test_missing_path_fails_before_success_and_next_node(tmp_path):
    events=[]
    with pytest.raises(ValueError,match='字段不存在'):
        execute_graph(flow([dict(name='uid',path='data.id'),dict(name='name',path='missing')]),Phone(None,'p',tmp_path),threading.Event(),events.append)
    assert not any(e['node']=='l' for e in events)
    assert events[-1]['status']=='failed'


@pytest.mark.parametrize('simulate',[False,True])
def test_extract_multiple_paths_are_relative_to_original_source(tmp_path,simulate):
    g=flow([dict(name='uid',path='data.id'),dict(name='name',path='data.name')])
    n=g['nodes'][1];n['type']='json_extract';n['params'].update(path='data.id',missing='fail',default='fallback')
    result=execute_graph(g,Phone(None,'p',tmp_path),threading.Event(),lambda e:None,simulate=simulate)
    assert result['payload']==42 and result['uid']==42 and result['name']=='小王'


def test_extract_multiple_default_and_failure(tmp_path):
    g=flow([dict(name='uid',path='data.id'),dict(name='name',path='missing')])
    n=g['nodes'][1];n['type']='json_extract';n['params'].update(path='',missing='default',default='fallback')
    result=execute_graph(g,Phone(None,'p',tmp_path),threading.Event(),lambda e:None)
    assert result['name']=='fallback' and result['payload']['data']['id']==42
    n['params']['missing']='fail'
    with pytest.raises(ValueError,match='字段不存在'):
        execute_graph(g,Phone(None,'p',tmp_path),threading.Event(),lambda e:None)
