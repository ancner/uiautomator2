from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import threading
from urllib.parse import parse_qs, urlparse
from unittest.mock import Mock

import pytest

from phoneflow.catalog import CATALOG
from phoneflow.data_actions import extract_json, http_request, prepare_http
from phoneflow.graph import Cancelled, execute_graph, resolve
from phoneflow.phone import Phone


@pytest.fixture
def endpoint():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass
        def do_GET(self): self.reply()
        def do_POST(self): self.reply()
        def reply(self):
            data = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode("utf-8")
            result = dict(data={"items": [{"name": "测试商品"}]}, body=data,
                          query=parse_qs(urlparse(self.path).query), auth=self.headers.get("Authorization"),
                          content_type=self.headers.get("Content-Type"))
            content = json.dumps(result, ensure_ascii=False).encode("utf-8")
            self.send_response(422 if self.path.startswith("/error") else 200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    worker.join()


def params(**overrides):
    return {**{f["key"]: f["default"] for f in CATALOG["http_request"]["fields"]}, **overrides}


def request(p, variables=None):
    return http_request(prepare_http(p, variables or {}, resolve), threading.Event(), Cancelled)


def test_http_query_headers_json_encoding(endpoint):
    value = '双引号"和换行\n测试'
    result = request(params(url=endpoint, method="POST", body_type="json", body='{"name":"${name}","items":["${name}"]}',
                            query='{"q":"${name}"}', headers='{"Authorization":"Bearer ${token}"}'), {"name": value, "token": "test-only"})
    assert result["status"] == 200
    assert result["json"]["query"]["q"] == [value]
    assert result["json"]["auth"] == "Bearer test-only"
    assert json.loads(result["json"]["body"]) == {"name": value, "items": [value]}
    assert result["json"]["content_type"] == "application/json"


def test_form_and_text_bodies(endpoint):
    result = request(params(url=endpoint, method="POST", body_type="form", body='{"a":"中文"}'))
    assert parse_qs(result["json"]["body"]) == {"a": ["中文"]}
    result = request(params(url=endpoint, method="POST", body_type="text", body="原始中文"))
    assert result["json"]["body"] == "原始中文"
    result = request(params(url=endpoint, method="POST", body_type="json", body="null"))
    assert result["json"]["body"] == "null"


def test_error_response_can_be_inspected(endpoint):
    with pytest.raises(ValueError, match="422"):
        request(params(url=endpoint + "/error"))
    assert request(params(url=endpoint + "/error", check_status="no"))["status"] == 422


def test_limit_validation_and_cancellation(endpoint, monkeypatch):
    monkeypatch.setattr("phoneflow.data_actions.MAX_RESPONSE_BYTES", 10)
    with pytest.raises(ValueError, match="响应超过"):
        request(params(url=endpoint))
    with pytest.raises(ValueError, match="http"):
        request(params(url="file:///something"))
    with pytest.raises(ValueError, match="JSON 对象"):
        request(params(url=endpoint, headers="[]"))
    stop = threading.Event()
    stop.set()
    with pytest.raises(Cancelled):
        http_request(prepare_http(params(url=endpoint), {}, resolve), stop, Cancelled)


def test_extract_paths_and_missing_values():
    source = '{"data":{"items":[{"name":"中文","active":false,"empty":null}]},"a.b":{"x/y":3}}'
    assert extract_json(source, "data.items[0].name") == "中文"
    assert extract_json(source, "data.items[0].active") is False
    assert extract_json(source, "data.items[0].empty") is None
    assert extract_json(source, "/a.b/x~1y") == 3
    assert extract_json(source, "data.items[4]", "default", "missing") == "missing"
    with pytest.raises(ValueError, match="字段不存在"): extract_json(source, "data.missing")
    with pytest.raises(ValueError, match="格式无效"): extract_json(source, "data..items")
    with pytest.raises(ValueError, match="JSON 解析失败"): extract_json("not json", "data")
    assert resolve("${value}", {"value": None}) == "null"
    assert resolve("${value}", {"value": False}) == "false"


def data_graph(url):
    specs = [("start", {}), ("http_request", params(url=url, mock_json='{"data":{"items":[{"name":"模拟商品"}]}}')),
             ("json_extract", {"source": "${response}", "path": "json.data.items[0].name", "output": "name"}),
             ("send_keys", {"value": "${name}"}), ("end", {})]
    return dict(version=1, name="接口数据输入手机", nodes=[dict(id=str(i), type=k, params=p) for i, (k, p) in enumerate(specs)],
                edges=[dict(source=str(i), target=str(i+1), port="next") for i in range(4)])


def test_http_extract_drives_phone_input(endpoint, tmp_path):
    raw = Mock()
    values = execute_graph(data_graph(endpoint), Phone(raw, "phone", tmp_path), threading.Event(), lambda e: None)
    assert values["name"] == "测试商品"
    raw.send_keys.assert_called_once_with("测试商品")


def test_simulation_parses_mock_data_without_network(tmp_path, monkeypatch):
    network = Mock(side_effect=AssertionError("不应连接网络"))
    monkeypatch.setattr("phoneflow.data_actions.requests.Session", network)
    result = execute_graph(data_graph("https://not-used.invalid/api"), Phone(None, "phone", tmp_path), threading.Event(), lambda e: None, simulate=True)
    assert result["name"] == "模拟商品"
    network.assert_not_called()


def test_json_parse_node(tmp_path):
    graph = data_graph("https://not-used.invalid")
    graph["nodes"][1] = dict(id="1", type="json_parse", params={"source": '{"json":{"data":{"items":[{"name":"本地解析"}]}}}', "output": "response"})
    result = execute_graph(graph, Phone(None, "phone", tmp_path), threading.Event(), lambda e: None, simulate=True)
    assert result["name"] == "本地解析"


def test_local_api_mode_needs_no_phone(endpoint, tmp_path, monkeypatch):
    from phoneflow.web import Studio
    from tests.test_studio import wait_job
    monkeypatch.setattr("phoneflow.web.discover", Mock(side_effect=AssertionError("不应读取手机")))
    studio = Studio(tmp_path, Mock(side_effect=AssertionError("不应连接手机")))
    graph = data_graph(endpoint)
    graph["nodes"][3] = dict(id="3", type="log", params={"value": "${name}"})
    saved = studio.save_flow({"graph": graph})
    result = wait_job(studio, studio.start({"flow_id": saved["id"], "local": True})["id"])
    assert result["status"] == "passed"
    assert result["devices"]["本机"]["variables"]["name"] == "测试商品"
    saved = studio.save_flow({"graph": data_graph(endpoint)})
    with pytest.raises(ValueError, match="不能包含手机"):
        studio.start({"flow_id": saved["id"], "local": True})
