import json
from pathlib import Path
import threading
import time
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest

from phoneflow.catalog import CATALOG
from phoneflow.graph import Cancelled, execute_action, execute_graph, validate_graph
from phoneflow.phone import Phone
from phoneflow.web import Studio, example_graph, make_server


def graph_with(nodes, edges):
    return dict(version=1, name="测试", nodes=[dict(id=i, type=t, params=p, label=t, x=0, y=0) for i, t, p in nodes], edges=[dict(source=a, port=b, target=c) for a, b, c in edges])


def test_branch_repeat_and_variables(tmp_path):
    graph = graph_with([("s", "start", {}), ("v", "set_variable", {"output": "message", "value": "Hello ${serial}"}),
                        ("r", "repeat", {"count": 3}), ("l", "log", {"value": "${message}"}),
                        ("c", "compare", {"left": "${message}", "operator": "contains", "right": "phone"}),
                        ("e", "end", {}), ("f", "end", {})],
                       [("s", "next", "v"), ("v", "next", "r"), ("r", "body", "l"), ("l", "next", "r"),
                        ("r", "done", "c"), ("c", "yes", "e"), ("c", "no", "f")])
    events = []
    result = execute_graph(graph, Phone(None, "phone-1", tmp_path), threading.Event(), events.append)
    assert result["message"] == "Hello phone-1"
    assert len([e for e in events if e["node"] == "l" and e["status"] == "passed"]) == 3
    assert events[-1]["node"] == "e"


@pytest.mark.parametrize("change", [
    lambda g: g["edges"].pop(),
    lambda g: g["nodes"].append(dict(id="orphan", type="end", params={})),
    lambda g: g["edges"].append(dict(source="n0", target="n2", port="next")),
    lambda g: g["nodes"][1].update(params={"package": "", "timeout": 10}),
    lambda g: g["nodes"][2].update(params={"filename": "../bad.png"}),
    lambda g: g["nodes"][1].update(params={"package": "x", "timeout": float("nan")}),
])
def test_invalid_graphs_rejected(change):
    graph = example_graph()
    change(graph)
    with pytest.raises(ValueError): validate_graph(graph)


def test_stop_interrupts_wait(tmp_path):
    graph = graph_with([("s", "start", {}), ("d", "delay", {"seconds": 30}), ("e", "end", {})], [("s", "next", "d"), ("d", "next", "e")])
    stop = threading.Event()
    timer = threading.Timer(.05, stop.set)
    timer.start()
    started = time.monotonic()
    with pytest.raises(Cancelled): execute_graph(graph, Phone(None, "a", tmp_path), stop, lambda e: None)
    timer.join()
    assert time.monotonic() - started < 2


def test_xpath_long_press_uses_center_and_duration(tmp_path):
    raw = Mock()
    raw.xpath.return_value.get.return_value.center.return_value = (120, 300)
    execute_action("long_click", dict(selector={"xpath": "//*[@text='test']"}, timeout=2, duration=1.5),
                   Phone(raw, "phone", tmp_path), {}, threading.Event())
    raw.long_click.assert_called_once_with(120, 300, duration=1.5)


def test_undefined_variables_and_loop_limit(tmp_path):
    graph = graph_with([("s", "start", {}), ("l", "log", {"value": "${missing}"}), ("e", "end", {})], [("s", "next", "l"), ("l", "next", "e")])
    with pytest.raises(ValueError, match="变量未定义"):
        execute_graph(graph, Phone(None, "a", tmp_path), threading.Event(), lambda e: None)
    with pytest.raises(RuntimeError, match="超过"):
        execute_graph(example_graph(), Phone(None, "a", tmp_path), threading.Event(), lambda e: None, simulate=True, max_steps=1)


@pytest.mark.parametrize("kind", [k for k in CATALOG if k not in {"repeat", "while", "http_request", "json_parse", "json_extract", "scroll_find"} and not k.startswith(("ocr_", "image_"))])
def test_every_component_has_real_adapter(kind, tmp_path):
    raw = Mock()
    raw.window_size.return_value = (1080, 1920)
    raw.app_wait.return_value = 123
    raw.return_value.exists = True
    raw.return_value.wait.return_value = True
    raw.return_value.get_text.return_value = "hello"
    raw.dump_hierarchy.return_value = "<hierarchy/>"
    raw.shell.return_value = SimpleNamespace(exit_code=0, output="ok")
    raw.device_info = {"model": "test"}
    raw.clipboard = "hello"
    p = {f["key"]: f["default"] for f in CATALOG[kind]["fields"]}
    if "selector" in p: p["selector"] = {"text": "test"}
    if kind == "wait_gone": raw.return_value.exists = False
    if kind == "delay": p["seconds"] = 0
    execute_action(kind, p, Phone(raw, "phone", tmp_path), {}, threading.Event())


def wait_job(studio, job_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        value = studio.snapshot(job_id)
        if value["status"] not in {"running", "stopping"}: return value
        time.sleep(.02)
    raise AssertionError("任务没有完成")


def test_saved_simulation_persistence_and_no_connection(tmp_path):
    connector = Mock(side_effect=AssertionError("模拟模式不能连接设备"))
    studio = Studio(tmp_path, connector)
    saved = studio.save_flow({"graph": example_graph()})
    job = studio.start({"flow_id": saved["id"], "simulate": True})
    result = wait_job(studio, job["id"])
    assert result["status"] == "passed"
    connector.assert_not_called()
    restarted = Studio(tmp_path)
    assert restarted.snapshot(job["id"])["status"] == "passed"
    assert (tmp_path / "runs" / job["id"] / "events.jsonl").is_file()


def test_parallel_device_isolation_and_reservation(tmp_path, monkeypatch):
    barrier = threading.Barrier(2)
    released = threading.Event()
    def connect(serial):
        barrier.wait(timeout=3)
        if serial == "bad": raise ConnectionError("offline")
        released.wait(3)
        raw = Mock()
        raw.app_wait.return_value = 1
        return raw
    monkeypatch.setattr("phoneflow.web.discover", lambda: [SimpleNamespace(serial=s, state="device") for s in ["ok", "bad"]])
    studio = Studio(tmp_path, connect)
    job = studio.start(dict(flow_id="example", serials=["ok", "bad"], workers=2))
    with pytest.raises(ValueError, match="正在执行"):
        studio.start(dict(flow_id="example", serials=["ok"]))
    released.set()
    result = wait_job(studio, job["id"])
    assert result["devices"]["ok"]["status"] == "passed"
    assert result["devices"]["bad"]["status"] == "failed"
    assert not studio.busy


def test_http_roundtrip_and_origin_guard(tmp_path):
    studio = Studio(tmp_path)
    server = make_server(studio, 0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    def request(path, payload=None, **headers):
        if payload is not None: headers["Content-Type"] = "application/json"
        req = Request(base + path, data=json.dumps(payload).encode() if payload is not None else None, headers=headers)
        with urlopen(req, timeout=3) as response: return response.read()
    try:
        assert b"PhoneFlow Studio" in request("/")
        assert len(json.loads(request("/api/catalog"))) == len(CATALOG)
        saved = json.loads(request("/api/flows", {"graph": example_graph()}))
        assert json.loads(request("/api/flows/"+saved["id"]))["name"] == example_graph()["name"]
        assert json.loads(request("/api/validate", {"graph": example_graph()}))["ok"]
        for headers in [{"Origin": "https://evil.example"}, {"Host": "evil.example"}]:
            with pytest.raises(HTTPError) as error: request("/api/runs", {"flow_id": "example", "simulate": True}, **headers)
            assert error.value.code == 403
        with pytest.raises(HTTPError): request("/artifacts/../../pyproject.toml")
    finally:
        server.shutdown()
        server.server_close()
        thread.join(3)
