"""仅监听回环地址的本地画布服务，不依赖额外 Web 开发环境。"""
from concurrent.futures import ThreadPoolExecutor
import copy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import threading
import traceback
from urllib.parse import urlparse, unquote, quote
from uuid import uuid4

from .catalog import CATALOG
from .cli import discover, select_devices
from .graph import Cancelled, execute_graph, validate_graph
from .phone import Phone
from .runner import device_folder
from .templates import TemplateStore, decode_image, encode_image, demo_scene
from .vision import annotated_image, match_image
from .inspection import parse_hierarchy


def atomic_json(path, value):
    temp = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def example_graph():
    kinds = [("start", {}), ("app_start", {"package": "com.android.settings", "timeout": 10}),
             ("screenshot", {"filename": "settings.png"}), ("press", {"key": "home"}), ("end", {})]
    return dict(version=1, name="打开设置并截图", nodes=[dict(id=f"n{i}", type=k, label=CATALOG[k]["label"], params=p, x=120 + i * 260, y=190) for i, (k, p) in enumerate(kinds)],
                edges=[dict(source=f"n{i}", target=f"n{i+1}", port="next") for i in range(len(kinds) - 1)])


def readonly_graph():
    graph = example_graph()
    graph["name"] = "读取当前画面（不点击手机）"
    replacements = [("device_info", {"output": "device"}), ("screenshot", {"filename": "screen.png"}), ("dump_ui", {"filename": "hierarchy.xml"})]
    for node, (kind, params) in zip(graph["nodes"][1:4], replacements):
        node.update(type=kind, label=CATALOG[kind]["label"], params=params)
    return graph


def api_example_graph():
    graph = example_graph()
    graph["name"] = "接口取数 → 提取字段 → 记录日志"
    operations = [("http_request", {"url": "http://127.0.0.1:8876/api/sample-data", "output": "response"}),
                  ("json_extract", {"source": "${response}", "path": "json.data.items[0].name", "output": "name"}),
                  ("log", {"value": "接口获取的内容：${name}"})]
    operations[0][1]["mock_json"] = '{"data":{"items":[{"name":"模拟示例文本"}]}}'
    for node, (kind, params) in zip(graph["nodes"][1:4], operations):
        node.update(type=kind, label=CATALOG[kind]["label"], params=params)
    return graph


def ocr_example_graph():
    graph = example_graph()
    graph["name"] = "OCR 识别当前屏幕文字"
    operations = [("ocr_read", {"language": "auto", "timeout": 30, "output": "ocr_result"}),
                  ("json_extract", {"source": "${ocr_result}", "path": "text", "output": "screen_text"}),
                  ("log", {"value": "${screen_text}"})]
    for node, (kind, params) in zip(graph["nodes"][1:4], operations):
        node.update(type=kind, label=CATALOG[kind]["label"], params=params)
    return graph


class Studio:
    def __init__(self, root, connector=None):
        self.root = Path(root).resolve()
        self.flows = self.root / "flows"
        self.runs = self.root / "runs"
        self.deleted_flows = self.root / "deleted_flows"
        self.deleted_flows.mkdir(parents=True, exist_ok=True)
        self.purged_flows = self.root / 'purged_flows'
        self.purged_flows.mkdir(parents=True, exist_ok=True)
        self.templates = TemplateStore(self.root / "templates")
        self.flows.mkdir(parents=True, exist_ok=True)
        self.runs.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.jobs = {}
        self.busy = set()
        self.connector = connector
        if not (self.flows / "example.json").exists() and not (self.deleted_flows / "example.json").exists() and not (self.purged_flows / "example.json").exists():
            atomic_json(self.flows / "example.json", dict(id="example", **example_graph()))
        if not (self.flows / "read-screen.json").exists() and not (self.deleted_flows / "read-screen.json").exists() and not (self.purged_flows / "read-screen.json").exists():
            atomic_json(self.flows / "read-screen.json", dict(id="read-screen", **readonly_graph()))
        if not (self.flows / "api-example.json").exists() and not (self.deleted_flows / "api-example.json").exists() and not (self.purged_flows / "api-example.json").exists():
            atomic_json(self.flows / "api-example.json", dict(id="api-example", **api_example_graph()))
        if not (self.flows / "ocr-example.json").exists() and not (self.deleted_flows / "ocr-example.json").exists() and not (self.purged_flows / "ocr-example.json").exists():
            atomic_json(self.flows / "ocr-example.json", dict(id="ocr-example", **ocr_example_graph()))

    def flow_path(self, flow_id):
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", flow_id): raise ValueError("无效的流程 ID")
        return self.flows / (flow_id + ".json")

    def list_flows(self):
        results = []
        for path in self.flows.glob("*.json"):
            graph = json.loads(path.read_text(encoding="utf-8"))
            results.append(dict(id=path.stem, name=graph.get("name", path.stem), nodes=len(graph.get("nodes", [])), updated=path.stat().st_mtime))
        return sorted(results, key=lambda x: x["updated"], reverse=True)

    def save_flow(self, payload):
        graph = payload.get("graph")
        # 允许保存尚未连好的草稿，执行时再做完整图校验。
        if not isinstance(graph, dict) or graph.get("version") != 1 or not isinstance(graph.get("nodes"), list) or not isinstance(graph.get("edges"), list) or len(graph["nodes"]) > 500 or len(graph["edges"]) > 1000:
            raise ValueError("无效的流程草稿")
        if not isinstance(graph.get("name"), str) or not graph["name"].strip(): raise ValueError("请填写流程名称")
        flow_id = payload.get("id") or uuid4().hex
        with self.lock:
            path = self.flow_path(flow_id)
            if payload.get('id') and not path.exists():
                raise ValueError('流程已被删除或不存在，请另存为新流程')
            atomic_json(path, dict(graph, id=flow_id))
        return dict(id=flow_id)

    def delete_flow(self, flow_id):
        path = self.flow_path(flow_id)
        with self.lock:
            if not path.exists(): raise ValueError('流程已删除或不存在')
            path.replace(self.deleted_flows / path.name)
        return {'ok': True}

    def list_deleted_flows(self):
        with self.lock:
            return [dict(id=p.stem, name=json.loads(p.read_text(encoding='utf-8')).get('name',p.stem)) for p in self.deleted_flows.glob('*.json')]

    def restore_flow(self, flow_id):
        path = self.flow_path(flow_id)
        with self.lock:
            source = self.deleted_flows / path.name
            if path.exists(): raise ValueError('同 ID 流程已存在，不能覆盖')
            if not source.exists(): raise ValueError('回收站中没有此流程')
            source.replace(path)
        return {'ok': True}

    def purge_flows(self, ids):
        if not isinstance(ids, list) or not ids or len(ids) > 1000 or not all(isinstance(i,str) for i in ids) or len(set(ids)) != len(ids):
            raise ValueError('请选择要永久删除的回收站流程（最多 1000 个）')
        paths = [self.deleted_flows / self.flow_path(i).name for i in ids]
        with self.lock:
            if any(not p.exists() for p in paths): raise ValueError('回收站内容已变化，请刷新后再删除')
            for p in paths:
                # Retain only a tombstone ID so built-in examples do not reappear on restart.
                atomic_json(self.purged_flows / p.name, {'id': p.stem})
                p.unlink()
        return {'ok': True, 'count': len(paths)}

    def visual_capture(self, serial):
        select_devices(discover(), [serial])
        with self.lock:
            if serial in self.busy: raise ValueError("手机正在执行任务，请结束后再截取模板")
            self.busy.add(serial)
        try:
            import uiautomator2 as u2
            raw = (self.connector or u2.connect)(serial)
            image = raw.screenshot()
            return dict(image=encode_image(image), width=image.width, height=image.height)
        finally:
            with self.lock: self.busy.discard(serial)

    def visual_test(self, payload):
        params = {f["key"]: copy.deepcopy(f["default"]) for f in CATALOG["image_find"]["fields"]}
        params.update(payload.get("params", {}))
        # 使用同一套字段范围校验，预览始终只识别、不点击。
        check = dict(version=1, nodes=[dict(id="s", type="start"), dict(id="v", type="image_find", params={k:v for k,v in params.items() if k in {f['key'] for f in CATALOG['image_find']['fields']}}), dict(id="e", type="end")],
                     edges=[dict(source="s", target="v", port="next"), dict(source="v", target="e", port="next")])
        validate_graph(check)
        screen = decode_image(payload.get("image"))
        result = match_image(screen, self.templates.get(params["template"]), params)
        return dict(result, image=encode_image(annotated_image(screen, result)))

    def event(self, job, serial, event):
        with self.lock:
            record = dict(event, serial=serial, time=datetime.now(timezone.utc).isoformat())
            job["events"].append(record)
            job["events"] = job["events"][-1000:]
            with (self.runs / job["id"] / "events.jsonl").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def start(self, payload):
        # 始终从磁盘读取已保存的流程，保证运行与保存版本一致。
        graph = json.loads(self.flow_path(payload.get("flow_id", "")).read_text(encoding="utf-8"))
        validate_graph(graph)
        assets = self.templates.bundle(graph)
        simulate = payload.get("simulate", False)
        device_test = payload.get('device_test', False)
        if not isinstance(device_test, bool): raise ValueError('无设备测试模式必须为布尔值')
        if not isinstance(simulate, bool): raise ValueError("simulate 必须是布尔值")
        local = payload.get("local", False)
        if not isinstance(local, bool) or sum([local, simulate, device_test]) > 1: raise ValueError("执行模式无效")
        if local and any(n["type"] not in {"start", "end", "delay", "repeat", "while", "set_variable", "compare", "log", "http_request", "json_parse", "json_extract"} for n in graph["nodes"]):
            raise ValueError("仅接口模式不能包含手机操作组件，请选择连接的手机")
        workers = payload.get("workers", 4)
        if type(workers) is not int or not 1 <= workers <= 16: raise ValueError("并发数需要为 1～16 的整数")
        requested = payload.get("serials", [])
        if not isinstance(requested, list) or not all(isinstance(s, str) for s in requested): raise ValueError("设备列表格式不正确")
        no_device = simulate or local or device_test
        if not no_device and not requested: raise ValueError("请至少勾选一台手机")
        serials = ["模拟设备"] if simulate else ["无设备测试"] if device_test else ["本机"] if local else select_devices(discover(), requested)
        with self.lock:
            if len([j for j in self.jobs.values() if j["status"] in {"running", "stopping"}]) >= 8: raise ValueError("同时运行的任务已达到上限")
            occupied = self.busy.intersection(serials) if not no_device else set()
            if occupied: raise ValueError("设备正在执行其他任务：" + ", ".join(occupied))
            run_id = uuid4().hex
            folder = self.runs / run_id
            folder.mkdir()
            atomic_json(folder / "flow.json", graph)
            # 把模板也冻结在任务快照中，避免流程修改影响正在运行的手机。
            store = TemplateStore(folder / "templates")
            store.import_bundle(assets)
            job = dict(id=run_id, flow_id=payload['flow_id'], name=graph["name"], status="running", simulate=simulate, local=local, device_test=device_test,
                       created=datetime.now(timezone.utc).isoformat(), events=[], devices={s: {"status": "queued"} for s in serials}, stop=threading.Event())
            self.jobs[run_id] = job
            if not no_device: self.busy.update(serials)
        threading.Thread(target=self._run, args=(job, graph, serials, workers), daemon=True).start()
        return {"id": run_id}

    def _run(self, job, graph, serials, workers):
        def execute(serial):
            folder = self.runs / job["id"] / device_folder(serial)
            folder.mkdir()
            phone = None
            result = {"status": "running"}
            with self.lock: job["devices"][serial] = result
            try:
                if job["stop"].is_set(): raise Cancelled("用户停止任务")
                if job["simulate"] or job["local"] or job.get('device_test'):
                    raw = None
                else:
                    import uiautomator2 as u2
                    raw = (self.connector or u2.connect)(serial)
                    raw.implicitly_wait(10)
                phone = Phone(raw, serial, folder)
                phone.template_store = TemplateStore(self.runs / job["id"] / "templates")
                variables = execute_graph(graph, phone, job["stop"], lambda e: self.event(job, serial, e), simulate=job["simulate"], device_test=job.get('device_test', False))
                result = dict(status="passed", variables=variables)
            except Cancelled as exc:
                result = dict(status="cancelled", error=str(exc))
            except Exception as exc:
                result = dict(status="failed", error=f"{type(exc).__name__}: {exc}")
                (folder / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
                self.event(job, serial, dict(status="failed", label="设备任务失败", error=result["error"]))
                if phone and phone.raw is not None:
                    for name, capture in [("screenshot", lambda: phone.screenshot("failure.png")), ("hierarchy", lambda: (folder / "failure.xml").write_text(phone.raw.dump_hierarchy(), encoding="utf-8"))]:
                        try: capture()
                        except Exception as err: result.setdefault("capture_errors", {})[name] = str(err)
            finally:
                atomic_json(folder / "result.json", result)
                with self.lock: job["devices"][serial] = result
        try:
            with ThreadPoolExecutor(max_workers=min(workers, len(serials))) as pool:
                list(pool.map(execute, serials))
            with self.lock:
                states = [r["status"] for r in job["devices"].values()]
                job["status"] = "failed" if "failed" in states else "cancelled" if "cancelled" in states else "passed"
        except Exception as exc:
            with self.lock: job.update(status="failed", error=str(exc))
        finally:
            with self.lock:
                if not job["simulate"] and not job["local"] and not job.get('device_test'): self.busy.difference_update(serials)
                atomic_json(self.runs / job["id"] / "summary.json", self.snapshot(job["id"]))

    def snapshot(self, run_id):
        if not re.fullmatch(r"[a-f0-9]{32}", run_id): raise ValueError("无效任务 ID")
        with self.lock:
            if run_id in self.jobs:
                return copy.deepcopy({k: v for k, v in self.jobs[run_id].items() if k != "stop"})
        path = self.runs / run_id / "summary.json"
        if path.exists(): return json.loads(path.read_text(encoding="utf-8"))
        # 服务意外退出时保留流程和日志，将未完成记录显式标记为 interrupted。
        folder = self.runs / run_id
        if not (folder / "flow.json").exists(): raise FileNotFoundError("任务不存在")
        graph = json.loads((folder / "flow.json").read_text(encoding="utf-8"))
        return dict(id=run_id, name=graph.get("name", "未完成任务"), status="interrupted", devices={}, events=[], simulate=False)

    def list_runs(self):
        folders = sorted(self.runs.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True)[:50]
        return [{k: v for k, v in self.snapshot(p.name).items() if k not in {"events", "devices"}} for p in folders if p.is_dir() and re.fullmatch(r"[a-f0-9]{32}", p.name)]

    def stop(self, run_id):
        with self.lock:
            job = self.jobs.get(run_id)
            if not job: raise ValueError("该任务已结束或属于上次服务会话")
            if job["status"] in {"running", "stopping"}:
                job["stop"].set()
                job["status"] = "stopping"
        return {"ok": True}

    def inspect_text(self, serial, language="auto"):
        from tempfile import TemporaryDirectory
        from .ocr import recognize
        import uiautomator2 as u2
        if language not in {"auto", "zh-Hans-CN", "en-US"}: raise ValueError("不支持的 OCR 语言")
        select_devices(discover(), [serial])
        with self.lock:
            if serial in self.busy: raise ValueError("设备正在执行任务，请结束后再读取文字")
            self.busy.add(serial)
        try:
            raw = (self.connector or u2.connect)(serial)
            screen = raw.screenshot()
            with TemporaryDirectory(prefix="phoneflow-ocr-") as folder:
                result = recognize(Phone(raw, serial, Path(folder)), language, 30, original=screen)
            return dict(image=encode_image(screen), width=screen.width, height=screen.height, lines=result["lines"])
        finally:
            with self.lock: self.busy.discard(serial)

    def inspect(self, serial):
        select_devices(discover(), [serial])
        with self.lock:
            if serial in self.busy: raise ValueError("设备正在执行任务，请结束后再刷新控件")
            self.busy.add(serial)
        try:
            import base64
            import io
            import uiautomator2 as u2
            raw = (self.connector or u2.connect)(serial)
            xml = raw.dump_hierarchy()
            image = raw.screenshot()
            stream = io.BytesIO()
            image.save(stream, format="PNG")
            elements = parse_hierarchy(xml)
            return dict(image="data:image/png;base64," + base64.b64encode(stream.getvalue()).decode(), width=image.width, height=image.height, elements=elements, xml=xml)
        finally:
            with self.lock: self.busy.discard(serial)


class Server(ThreadingHTTPServer):
    daemon_threads = True


def make_server(studio, port=8876):
    static = Path(__file__).parent / "static"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args): pass

        def send(self, value, status=200):
            data = json.dumps(value, ensure_ascii=False).encode()
            self.send_bytes(data, "application/json; charset=utf-8", status)

        def send_bytes(self, data, content_type, status=200):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; script-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def guard(self):
            host = self.headers.get("Host", "")
            allowed = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            if host not in allowed: raise PermissionError("只允许本机访问")
            origin = self.headers.get("Origin")
            if origin and origin not in {f"http://{h}" for h in allowed}: raise PermissionError("拒绝跨站请求")
            if self.headers.get("Sec-Fetch-Site") == "cross-site": raise PermissionError("拒绝跨站请求")

        def do_GET(self): self.handle_request(False)
        def do_POST(self): self.handle_request(True)

        def handle_request(self, post):
            try:
                self.guard()
                path = unquote(urlparse(self.path).path)
                if post:
                    if self.headers.get("Content-Type", "").split(";")[0] != "application/json": raise ValueError("需要 JSON 请求")
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 0 < size <= 32_000_000: raise ValueError("请求体过大或为空（上限 32 MB）")
                    body = json.loads(self.rfile.read(size))
                    if not isinstance(body, dict): raise ValueError("请求必须是 JSON 对象")
                    if path == "/api/flows": return self.send(studio.save_flow(body))
                    if path == "/api/flows/delete": return self.send(studio.delete_flow(body.get('id', '')))
                    if path == "/api/flows/restore": return self.send(studio.restore_flow(body.get('id', '')))
                    if path == "/api/flows/purge": return self.send(studio.purge_flows(body.get('ids')))
                    if path == "/api/templates": return self.send(studio.templates.save(body))
                    if path == "/api/templates/import":
                        studio.templates.import_bundle(body.get("assets", {}))
                        return self.send({"ok": True})
                    if path == "/api/templates/bundle": return self.send(studio.templates.bundle(body.get("graph", {})))
                    if path == "/api/visual/capture": return self.send(studio.visual_capture(body.get("serial", "")))
                    if path == "/api/visual/test": return self.send(studio.visual_test(body))
                    if path == "/api/validate":
                        validate_graph(body.get("graph"))
                        return self.send({"ok": True})
                    if path == "/api/runs": return self.send(studio.start(body), 202)
                    if path.startswith("/api/stop/"): return self.send(studio.stop(path.split("/")[-1]))
                    if path == "/api/inspect": return self.send(studio.inspect(body.get("serial", "")))
                    if path == "/api/inspect-text": return self.send(studio.inspect_text(body.get("serial", ""), body.get("language", "auto")))
                else:
                    if path == "/api/catalog": return self.send(list(CATALOG.values()))
                    if path == "/api/templates": return self.send(studio.templates.list())
                    if path == "/api/visual/demo":
                        screen, _ = demo_scene()
                        return self.send(dict(image=encode_image(screen), crop=dict(x=80, y=170, w=72, h=72)))
                    if path.startswith("/api/templates/"): return self.send(studio.templates.get(path.split("/")[-1]))
                    if path == "/api/sample-data": return self.send({"data": {"items": [{"name": "PhoneFlow 本地接口示例"}]}})
                    if path == "/api/devices":
                        with studio.lock: busy = set(studio.busy)
                        return self.send([dict(serial=d.serial, state=d.state, busy=d.serial in busy) for d in discover()])
                    if path == "/api/flows": return self.send(studio.list_flows())
                    if path == "/api/flows/deleted": return self.send(studio.list_deleted_flows())
                    if path.startswith("/api/flows/"): return self.send(json.loads(studio.flow_path(path.split("/")[-1]).read_text(encoding="utf-8")))
                    if path == "/api/runs": return self.send(studio.list_runs())
                    if path.startswith("/api/runs/"):
                        parts = path.strip("/").split("/")
                        if len(parts) == 3: return self.send(studio.snapshot(parts[2]))
                        if len(parts) == 4 and parts[3] == "files":
                            studio.snapshot(parts[2])
                            folder = studio.runs / parts[2]
                            return self.send([dict(name=str(p.relative_to(folder)).replace("\\", "/"), url=f"/artifacts/{parts[2]}/" + quote(str(p.relative_to(folder)).replace("\\", "/"))) for p in folder.rglob("*") if p.is_file() and p.suffix != ".tmp"])
                    if path.startswith("/artifacts/"):
                        file = (studio.runs / path.removeprefix("/artifacts/")).resolve()
                        if not file.is_relative_to(studio.runs) or not file.is_file(): raise FileNotFoundError("文件不存在")
                        return self.send_bytes(file.read_bytes(), mimetypes.guess_type(str(file))[0] or "application/octet-stream")
                    names = {"/": "index.html", "/app.js": "app.js", "/workspace.js": "workspace.js", "/vision.js": "vision.js", "/inspection.js": "inspection.js", "/style.css": "style.css"}
                    if path in names:
                        file = static / names[path]
                        return self.send_bytes(file.read_bytes(), (mimetypes.guess_type(str(file))[0] or "text/plain") + "; charset=utf-8")
                self.send({"error": "地址不存在"}, 404)
            except PermissionError as exc: self.send({"error": str(exc)}, 403)
            except FileNotFoundError as exc: self.send({"error": str(exc)}, 404)
            except (ValueError, TypeError, KeyError) as exc: self.send({"error": str(exc)}, 400)
            except Exception as exc: self.send({"error": f"{type(exc).__name__}: {exc}"}, 500)

    return Server(("127.0.0.1", port), Handler)


def serve(port=8876, data="studio_data"):
    server = make_server(Studio(data), port)
    print(f"PhoneFlow Studio 已启动：http://127.0.0.1:{server.server_port}  （Ctrl+C 停止服务）", flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()
