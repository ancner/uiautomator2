import json
import threading
from urllib.request import Request, urlopen
import pytest
from phoneflow.web import Studio, example_graph, make_server


def test_delete_restore_and_reject_stale_save(tmp_path):
    studio=Studio(tmp_path)
    graph=example_graph();saved=studio.save_flow({'graph':graph});flow_id=saved['id']
    studio.delete_flow(flow_id)
    assert not any(f['id']==flow_id for f in studio.list_flows())
    assert any(f['id']==flow_id for f in studio.list_deleted_flows())
    with pytest.raises(ValueError,match='已被删除'):
        studio.save_flow({'id':flow_id,'graph':graph})
    studio.restore_flow(flow_id)
    assert json.loads(studio.flow_path(flow_id).read_text(encoding='utf-8'))['nodes']==graph['nodes']
    assert not studio.list_deleted_flows()
    with pytest.raises(ValueError):studio.restore_flow(flow_id)


def test_deleted_samples_do_not_reappear_and_paths_are_guarded(tmp_path):
    studio=Studio(tmp_path);studio.delete_flow('example')
    restarted=Studio(tmp_path)
    assert not any(f['id']=='example' for f in restarted.list_flows())
    for method in [restarted.delete_flow,restarted.restore_flow]:
        with pytest.raises(ValueError):method('../outside')


def test_deletion_http_routes(tmp_path):
    studio=Studio(tmp_path);server=make_server(studio,0)
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    base=f'http://127.0.0.1:{server.server_port}'
    def request(path,body=None):
        req=Request(base+path,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json'})
        with urlopen(req) as response:return json.load(response)
    try:
        request('/api/flows/delete',{'id':'example'})
        assert any(f['id']=='example' for f in request('/api/flows/deleted'))
        request('/api/flows/restore',{'id':'example'})
        assert any(f['id']=='example' for f in request('/api/flows'))
    finally:
        server.shutdown();server.server_close();thread.join()


def test_purge_single_and_batch_and_preserve_other_files(tmp_path):
    studio=Studio(tmp_path)
    studio.delete_flow('example');studio.delete_flow('read-screen')
    studio.purge_flows(['example'])
    assert not any(f['id']=='example' for f in studio.list_deleted_flows())
    assert studio.flow_path('api-example').exists()
    with pytest.raises(ValueError):studio.restore_flow('example')
    restarted=Studio(tmp_path)
    assert not restarted.flow_path('example').exists()
    # A stale clear request must not remove anything if some IDs are no longer in trash.
    with pytest.raises(ValueError):studio.purge_flows(['read-screen','example'])
    assert (studio.deleted_flows/'read-screen.json').exists()
    studio.purge_flows(['read-screen'])
    assert not studio.list_deleted_flows()
    with pytest.raises(ValueError):studio.purge_flows(['../outside'])
