from unittest.mock import Mock
import threading
import pytest
from phoneflow.inspection import parse_hierarchy, validate_selector
from phoneflow.graph import execute_graph, validate_graph
from phoneflow.phone import Phone


def hierarchy(text=''):
    return f'''<hierarchy><node class="android.widget.FrameLayout" resource-id="app:id/container" bounds="[0,0][400,800]">
    <node class="android.widget.EditText" package="app" resource-id="app:id/input" text="{text}" bounds="[10,20][200,60]"/>
    <node class="android.widget.EditText" package="app" resource-id="app:id/input" text="" bounds="[10,70][200,110]"/>
    <node class="android.widget.EditText" package="app" resource-id="" text="" bounds="[-1,120][200,160]"/>
    </node></hierarchy>'''


def test_empty_inputs_duplicate_ids_and_content_independence():
    empty, filled = parse_hierarchy(hierarchy()), parse_hierarchy(hierarchy('already-filled'))
    assert len(empty) == 4
    assert empty[1]['selectors'][0] == filled[1]['selectors'][0]
    assert empty[2]['selectors'][0]['selector'] == dict(resourceId='app:id/input', className='android.widget.EditText', packageName='app', instance=1)
    assert empty[2]['selectors'][0]['count'] == 2
    assert empty[3]['editable'] and not empty[3]['resourceId']
    assert empty[3]['bounds'][0] == -1
    assert empty[3]['parent'] == 0
    assert empty[3]['attributes']['resource-id'] == ''


@pytest.mark.parametrize('value',[{}, {'instance':0}, {'resourceId':'a','instance':True}, {'className':'a','instance':-1}, {'className':'a','instance':1.5}, {'xpath':'//*','text':'a'}, {'bad':'a'}, {'resourceId':''}])
def test_invalid_combinations(value):
    with pytest.raises(ValueError): validate_selector(value)


def test_composite_selector_graph_reaches_uiautomator(tmp_path):
    selector = parse_hierarchy(hierarchy())[2]['selectors'][0]['selector']
    graph = dict(version=1, name='input', nodes=[dict(id='s', type='start'), dict(id='i',type='input',params=dict(selector=selector,value='new value')),dict(id='e',type='end')], edges=[dict(source='s',port='next',target='i'),dict(source='i',port='next',target='e')])
    validate_graph(graph)
    raw=Mock()
    execute_graph(graph,Phone(raw,'test',tmp_path),threading.Event(),lambda e:None)
    raw.assert_called_with(**selector)
    raw.return_value.set_text.assert_called_once_with('new value')


def test_unique_id_has_no_content_or_index_dependency():
    result=parse_hierarchy('<hierarchy><node resource-id="app:id/email" class="android.widget.EditText" text="typed" bounds="[0,0][100,40]"/></hierarchy>')
    assert result[0]['selectors'][0]['selector']=={'resourceId':'app:id/email'}
