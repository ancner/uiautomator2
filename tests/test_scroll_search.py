import threading
from unittest.mock import Mock, patch
import pytest
from phoneflow.catalog import CATALOG
from phoneflow.graph import Cancelled, validate_graph, execute_graph
from phoneflow.phone import Phone
from phoneflow.scroll_search import scroll_find
from phoneflow.templates import TemplateStore


def params(**changes):
    p={f['key']:f['default'] for f in CATALOG['scroll_find']['fields']}
    p.update(settle=0, max_swipes=2)
    p.update(changes)
    return p


def graph(p):
    return dict(version=1,nodes=[dict(id='s',type='start'),dict(id='f',type='scroll_find',params=p),dict(id='e',type='end')],edges=[dict(source='s',target='f',port='next'),dict(source='f',target='e',port='next')])


@pytest.mark.parametrize('found_at',[0,1,2,None])
def test_text_stops_exactly_on_match(tmp_path,found_at):
    raw=Mock();raw.window_size.return_value=(101,201)
    phone=Phone(raw,'p',tmp_path)
    matches=[[],[],[]] if found_at is None else [[]]*found_at+[[dict(x=20,y=30,bounds=[10,20,30,40])]]
    with patch('phoneflow.scroll_search.recognize',return_value=dict(width=101,height=201)),patch('phoneflow.scroll_search.find_text',side_effect=matches):
        if found_at is None:
            with pytest.raises(TimeoutError):scroll_find(params(),phone,threading.Event(),Cancelled)
        else:
            result=scroll_find(params(),phone,threading.Event(),Cancelled)
            assert result['swipes']==found_at and result['x']==20
    assert raw.swipe.call_count==(2 if found_at is None else found_at)
    if raw.swipe.call_count:raw.swipe.assert_called_with(50,150,50,50,duration=.5)
    raw.click.assert_not_called()


def test_image_and_reverse_direction(tmp_path):
    raw=Mock();raw.window_size.return_value=(101,201)
    phone=Phone(raw,'p',tmp_path);phone.template_store=Mock()
    hit=dict(x=20,y=30,bounds=[10,20,30,40],score=.98)
    with patch('phoneflow.scroll_search.match_image',side_effect=[{'matches':[]},{'matches':[hit]}]),patch('phoneflow.scroll_search.annotated_image'):
        result=scroll_find(params(target_type='image',template='a'*32,page_direction='up'),phone,threading.Event(),Cancelled)
    assert result['swipes']==1 and result['score']==.98
    raw.swipe.assert_called_once_with(50,50,50,150,duration=.5)


def test_cancel_and_engine_error_never_swipe(tmp_path):
    raw=Mock();phone=Phone(raw,'p',tmp_path);stop=threading.Event()
    def capture(*args):stop.set();return dict(width=100,height=200)
    with patch('phoneflow.scroll_search.recognize',side_effect=capture):
        with pytest.raises(Cancelled):scroll_find(params(),phone,stop,Cancelled)
    stop.clear()
    with patch('phoneflow.scroll_search.recognize',side_effect=RuntimeError('OCR unavailable')):
        with pytest.raises(RuntimeError):scroll_find(params(),phone,stop,Cancelled)
    raw.swipe.assert_not_called()


def test_validation_simulation_and_template_references(tmp_path):
    p=params(settle=.1);g=graph(p);validate_graph(g)
    result=execute_graph(g,Phone(None,'p',tmp_path),threading.Event(),lambda e:None,simulate=True)
    assert result['result']['simulated']
    assert not TemplateStore.references(g)
    p.update(target_type='image',template='a'*32,text='')
    validate_graph(g);assert TemplateStore.references(g)=={'a'*32}
    p['template']=''
    with pytest.raises(ValueError):validate_graph(g)
    p.update(target_type='text',text='find',swipe_top=.9,swipe_bottom=.2)
    with pytest.raises(ValueError):validate_graph(g)


def test_target_outside_region_does_not_stop_search(tmp_path):
    raw=Mock();phone=Phone(raw,'p',tmp_path)
    with patch('phoneflow.scroll_search.recognize',return_value=dict(width=100,height=200)),patch('phoneflow.scroll_search.find_text',return_value=[dict(x=20,y=30,bounds=[10,20,30,40])]):
        with pytest.raises(TimeoutError):scroll_find(params(max_swipes=0,top=.5),phone,threading.Event(),Cancelled)
    raw.swipe.assert_not_called()


@pytest.mark.parametrize('direction,expected',[('left',(25,100,75,100)),('right',(75,100,25,100))])
def test_horizontal_scroll(direction,expected,tmp_path):
    raw=Mock();raw.window_size.return_value=(101,201);phone=Phone(raw,'p',tmp_path)
    with patch('phoneflow.scroll_search.recognize',return_value=dict(width=101,height=201)),patch('phoneflow.scroll_search.find_text',side_effect=[[],[dict(x=20,y=30,bounds=[10,20,30,40])]]):
        result=scroll_find(params(page_direction=direction),phone,threading.Event(),Cancelled)
    raw.swipe.assert_called_once_with(*expected,duration=.5)
    assert result['swipes']==1


def test_horizontal_validation():
    validate_graph(graph(params(settle=.1,page_direction='left')))
    with pytest.raises(ValueError,match='左边界'):
        validate_graph(graph(params(settle=.1,swipe_left=.8,swipe_right=.2)))


@pytest.mark.parametrize('xpath',[False,True])
def test_element_search_uses_selected_locator_and_stops(tmp_path,xpath):
    from unittest.mock import PropertyMock
    raw=Mock();raw.window_size.return_value=(101,201)
    selector={'xpath':'//*[@resource-id="app:id/target"]'} if xpath else {'resourceId':'app:id/target','className':'android.widget.EditText','instance':1}
    element=raw.xpath.return_value if xpath else raw.return_value
    if xpath:
        element.all.side_effect=[[],[Mock(bounds=(10,20,90,60))]]
    else:
        type(element).exists=PropertyMock(side_effect=[False,True])
        element.info={'bounds':dict(left=10,top=20,right=90,bottom=60)}
    p=params(target_type='element',selector=selector)
    validate_graph(graph(dict(p,settle=.1)))
    with patch('phoneflow.scroll_search.recognize',side_effect=AssertionError('should not OCR')):
        result=scroll_find(p,Phone(raw,'p',tmp_path),threading.Event(),Cancelled)
    assert result['swipes']==1 and result['selector']==selector and result['x']==50
    raw.swipe.assert_called_once()
    raw.click.assert_not_called()
    if xpath:raw.xpath.assert_called_with(selector['xpath'])
    else:raw.assert_called_with(**selector)


def test_element_mode_requires_selector_and_simulates_without_phone(tmp_path):
    p=params(target_type='element',settle=.1)
    with pytest.raises(ValueError):validate_graph(graph(p))
    p['selector']={'resourceId':'app:id/target'}
    result=execute_graph(graph(p),Phone(None,'p',tmp_path),threading.Event(),lambda e:None,simulate=True)
    assert result['result']['simulated']


def test_text_picker_uses_same_screenshot_and_releases_device(tmp_path):
    from PIL import Image
    from phoneflow.web import Studio
    raw=Mock();screen=Image.new('RGB',(100,200));raw.screenshot.return_value=screen
    studio=Studio(tmp_path);studio.connector=Mock(return_value=raw)
    lines=[dict(text='目标',bounds=[10,20,40,50],words=[])]
    with patch('phoneflow.web.discover',return_value=[]),patch('phoneflow.web.select_devices'),patch('phoneflow.ocr.recognize',return_value={'lines':lines}) as recognize:
        result=studio.inspect_text('phone','auto')
        assert result['lines']==lines and result['width']==100
        assert result['image'].startswith('data:image/png;base64,')
        assert recognize.call_args.kwargs['original'] is screen
        raw.screenshot.assert_called_once()
        assert not studio.busy
        recognize.side_effect=RuntimeError('OCR failed')
        with pytest.raises(RuntimeError):studio.inspect_text('phone')
        assert not studio.busy
