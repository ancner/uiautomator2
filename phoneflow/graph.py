import copy
import itertools
import json
import math
from pathlib import Path
import re
import time

from .catalog import CATALOG
from .data_actions import extract_json, http_request, parse_json, prepare_http
from .ocr import execute_ocr
from .vision import execute_visual, validate_visual
from .inspection import validate_selector
from .scroll_search import scroll_find
from .data_actions import validate_bindings, extract_value


class Cancelled(Exception):
    pass


def validate_graph(graph):
    if not isinstance(graph, dict) or graph.get("version") != 1:
        raise ValueError("流程格式不正确：需要 version=1")
    nodes, edges = graph.get("nodes"), graph.get("edges")
    if not isinstance(nodes, list) or not 2 <= len(nodes) <= 500 or not isinstance(edges, list) or len(edges) > 1000:
        raise ValueError("流程需要 2～500 个节点，最多 1000 条连线")
    by_id = {}
    for node in nodes:
        if not isinstance(node, dict) or not re.fullmatch(r"[\w-]{1,80}", str(node.get("id", ""))):
            raise ValueError("节点 ID 无效")
        if node["id"] in by_id or node.get("type") not in CATALOG:
            raise ValueError("节点 ID 重复或组件类型不支持")
        by_id[node["id"]] = node
        spec = CATALOG[node["type"]]
        params = node.get("params", {})
        if not isinstance(params, dict):
            raise ValueError("节点参数必须为对象")
        if set(params) - {f["key"] for f in spec["fields"]}:
            raise ValueError(f"{spec['label']} 包含未定义的参数")
        for f in spec["fields"]:
            if f.get("target_type") and f["target_type"] != params.get("target_type", "text"):
                continue
            value = params.get(f["key"], copy.deepcopy(f["default"]))
            error = f"{node.get('label', spec['label'])}：{f['label']}"
            if f["type"] == "bindings":
                validate_bindings(value, params.get('output', 'result'))
            elif f["type"] == "selector":
                try:
                    validate_selector(value)
                except ValueError as exc:
                    raise ValueError(error + str(exc)) from exc
            elif f["type"] == "number":
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not f.get("min", -math.inf) <= value <= f.get("max", math.inf):
                    raise ValueError(error + "超出允许范围")
                if f["key"] in {"count", "max_swipes", "index", "scale_steps"} and int(value) != value:
                    raise ValueError(error + "必须为整数")
            elif not isinstance(value, str):
                raise ValueError(error + "必须为文字")
            elif f["type"] == "select" and value not in f["options"]:
                raise ValueError(error + "选项无效")
            elif f.get("required") and not value.strip():
                raise ValueError(error + "不能为空")
            if f["key"] == "output" and (not re.fullmatch(r"[A-Za-z_]\w{0,63}", value) or value == "serial"):
                raise ValueError(error + "需为变量名，且不能覆盖 serial")
            if f["key"] == "filename":
                safe_filename(value)
        if node["type"].startswith("image_") or (node["type"] == "scroll_find" and params.get("target_type") == "image"):
            merged = {f["key"]: f["default"] for f in spec["fields"]}
            merged.update(params)
            if not re.fullmatch(r"[0-9a-f]{32}", merged["template"]): raise ValueError("请先选择并保存图片模板")
            validate_visual(merged)
        if node["type"] == "scroll_find":
            merged = {f["key"]: f["default"] for f in spec["fields"]}
            merged.update(params)
            if not merged['left'] < merged['right'] or not merged['top'] < merged['bottom']:
                raise ValueError('搜索区域的左/上边界必须小于右/下边界')
            if not merged['swipe_top'] < merged['swipe_bottom']:
                raise ValueError('滑动上边界必须小于下边界')
            if not merged['swipe_left'] < merged['swipe_right']:
                raise ValueError('滑动左边界必须小于右边界')
    starts = [n["id"] for n in nodes if n["type"] == "start"]
    if len(starts) != 1 or not any(n["type"] == "end" for n in nodes):
        raise ValueError("需要恰好一个开始节点及至少一个结束节点")
    links = {}
    for edge in edges:
        if not isinstance(edge, dict):
            raise ValueError("连线格式无效")
        source, target, port = edge.get("source"), edge.get("target"), edge.get("port", "next")
        if source not in by_id or target not in by_id or port not in CATALOG[by_id[source]["type"]]["ports"]:
            raise ValueError("连线引用了无效节点或出口")
        if target == starts[0] or (source, port) in links:
            raise ValueError("不能连回开始节点，且每个出口只能连接一个目标")
        links[source, port] = target
    for node in nodes:
        for port in CATALOG[node["type"]]["ports"]:
            if (node["id"], port) not in links:
                raise ValueError(f"{node.get('label', CATALOG[node['type']]['label'])} 的 {port} 出口尚未连接")
    reached, pending = set(), [starts[0]]
    while pending:
        current = pending.pop()
        if current in reached:
            continue
        reached.add(current)
        pending.extend(target for (source, _), target in links.items() if source == current)
    if reached != set(by_id):
        raise ValueError("存在从开始节点无法到达的节点，请连接或删除")
    # 每个节点都应具有通向结束的路径，拒绝没有出口的死循环。
    ending = {n["id"] for n in nodes if n["type"] == "end"}
    while True:
        expanded = ending | {s for (s, _), t in links.items() if t in ending}
        if expanded == ending:
            break
        ending = expanded
    if ending != set(by_id):
        raise ValueError("存在无法到达结束的循环")
    return by_id, links, starts[0]


def safe_filename(value):
    if not isinstance(value, str) or not value or value in {".", ".."} or re.search(r'[\x00-\x1f\\/:*?"<>|]', value) or value.endswith((".", " ")):
        raise ValueError("产物名称必须是有效的单个文件名")
    if value.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)], *[f"LPT{i}" for i in range(1, 10)]}:
        raise ValueError("产物名称为系统保留名称")
    return value


def resolve(value, variables):
    if isinstance(value, list):
        return [resolve(item, variables) for item in value]
    if isinstance(value, dict):
        return {key: resolve(item, variables) for key, item in value.items()}
    if not isinstance(value, str):
        return value
    def replace(match):
        key = match.group(1)
        if key not in variables:
            raise ValueError(f"变量未定义：{key}")
        item = variables[key]
        return json.dumps(item, ensure_ascii=False) if item is None or isinstance(item, (dict, list, bool)) else str(item)
    return re.sub(r"\$\{([A-Za-z_]\w*)\}", replace, value)


def execute_action(kind, p, phone, variables, stop):
    d = phone.raw
    selector = p.get("selector", {})
    timeout = p.get("timeout", 10)
    if kind in {"start", "end"}:
        return None
    if kind == "delay":
        if stop.wait(p["seconds"]):
            raise Cancelled("用户停止任务")
    elif kind == "set_variable":
        return p["value"]
    elif kind == "log":
        return p["value"]
    elif kind == "http_request":
        return http_request(p, stop, Cancelled)
    elif kind == "json_parse":
        return parse_json(p["source"])
    elif kind == "json_extract":
        return extract_json(p["source"], p["path"], p["missing"], p["default"])
    elif kind == "scroll_find":
        return scroll_find(p, phone, stop, Cancelled)
    elif kind.startswith("ocr_"):
        return execute_ocr(kind, p, phone, stop, Cancelled)
    elif kind.startswith("image_"):
        return execute_visual(kind, p, phone, stop, Cancelled)
    elif kind == "branch":
        return phone.exists(timeout=timeout, **selector)
    elif kind in {"compare", "while"}:
        left, right = p["left"], p["right"]
        op = p["operator"]
        if op == "equals": return left == right
        if op == "not_equals": return left != right
        if op == "contains": return right in left
        if op == "greater": return float(left) > float(right)
        if op == "greater_equal": return float(left) >= float(right)
        if op == "less_equal": return float(left) <= float(right)
        return float(left) < float(right)
    elif kind == "click": phone.click(timeout=timeout, **selector)
    elif kind == "optional_click": return phone.click_if_exists(timeout=timeout, **selector)
    elif kind in {"wait_element", "assert_exists"}: phone.wait(timeout=timeout, **selector)
    elif kind == "wait_gone":
        deadline = time.monotonic() + timeout
        while phone.exists(**selector):
            if time.monotonic() >= deadline: raise TimeoutError("等待控件消失超时")
            if stop.wait(0.2): raise Cancelled("用户停止任务")
    elif kind in {"input", "clear_text"}: phone.input(p.get("value", ""), timeout=timeout, **selector)
    elif kind == "read_text":
        phone.wait(timeout=timeout, **selector)
        return phone._element(selector).get_text()
    elif kind == "long_click":
        phone.wait(timeout=timeout, **selector)
        element = phone._element(selector)
        if "xpath" in selector:
            element = element.get(timeout=timeout)
            d.long_click(*element.center(), duration=p["duration"])
        else:
            element.long_click(duration=p["duration"], timeout=timeout)
    elif kind == "scroll_to":
        for index in range(int(p["max_swipes"]) + 1):
            if stop.is_set(): raise Cancelled("用户停止任务")
            if phone.exists(**selector): return True
            if index < p["max_swipes"]: phone.swipe(p["direction"])
        raise TimeoutError("滚动后仍未找到目标控件")
    elif kind in {"tap", "double_tap", "hold", "swipe_points", "drag"}:
        width, height = d.window_size()
        def xy(x, y): return round(x * (width - 1)), round(y * (height - 1))
        if kind == "tap": d.click(*xy(p["x"], p["y"]))
        elif kind == "double_tap": d.double_click(*xy(p["x"], p["y"]))
        elif kind == "hold": d.long_click(*xy(p["x"], p["y"]), duration=p["duration"])
        else:
            action = d.swipe if kind == "swipe_points" else d.drag
            action(*xy(p["x1"], p["y1"]), *xy(p["x2"], p["y2"]), duration=p["duration"])
    elif kind == "swipe": phone.swipe(p["direction"], p["scale"])
    elif kind == "press": phone.press(p["key"])
    elif kind == "send_keys": d.send_keys(p["value"])
    elif kind == "app_start":
        d.app_start(p["package"])
        if not d.app_wait(p["package"], timeout=timeout, front=True): raise TimeoutError("应用未进入前台")
    elif kind in {"app_stop", "app_clear"}: getattr(d, kind)(p["package"])
    elif kind == "app_current": return d.app_current()
    elif kind == "wait_activity":
        if not d.wait_activity(p["activity"], timeout=timeout): raise TimeoutError("等待页面超时")
    elif kind in {"screen_on", "screen_off", "unlock", "open_notification", "open_quick_settings"}: getattr(d, kind)()
    elif kind == "orientation": d.set_orientation(p["orientation"])
    elif kind == "device_info": return d.device_info
    elif kind == "clipboard_set": d.set_clipboard(p["value"])
    elif kind == "clipboard_get": return d.clipboard
    elif kind == "screenshot": return str(phone.screenshot(safe_filename(p["filename"])).name)
    elif kind == "dump_ui":
        path = phone.output / safe_filename(p["filename"])
        path.write_text(d.dump_hierarchy(), encoding="utf-8")
        return path.name
    elif kind == "shell":
        result = d.shell(p["command"], timeout=timeout)
        if result.exit_code != 0: raise RuntimeError(f"Shell 退出码 {result.exit_code}：{result.output}")
        return result.output
    else:
        raise ValueError(f"未实现的操作：{kind}")


def execute_graph(graph, phone, stop, emit, *, simulate=False, device_test=False, max_steps=None):
    nodes, links, current = validate_graph(graph)
    variables = {"serial": phone.serial}
    counters = {}
    # An explicitly configured conditional loop may run until its condition changes or the user stops it.
    if max_steps is None and not any(n['type'] == 'while' for n in nodes.values()): max_steps = 10000
    mock_device = simulate or device_test
    for index in (itertools.count() if max_steps is None else range(max_steps)):
        if stop.is_set(): raise Cancelled("用户停止任务")
        node = nodes[current]
        kind = node["type"]
        event = dict(node=current, label=node.get("label") or CATALOG[kind]["label"], index=index + 1)
        emit(dict(event, status="running"))
        try:
            params = {f["key"]: copy.deepcopy(f["default"]) for f in CATALOG[kind]["fields"]}
            params.update(node.get("params", {}))
            p = prepare_http(params, variables, resolve) if kind == "http_request" else resolve(params, variables)
            port, result = "next", None
            if kind == 'while':
                if stop.wait(p['interval']): raise Cancelled('用户停止任务')
                result = execute_action(kind, p, phone, variables, stop)
                port = 'body' if result else 'done'
            elif kind == "repeat":
                count = counters.get(current, 0)
                if count < p["count"]:
                    counters[current] = count + 1
                    port, result = "body", count + 1
                else:
                    counters[current] = 0
                    port = "done"
            elif simulate and kind == "http_request":
                data = parse_json(params["mock_json"])
                result = dict(status=200, headers={"Content-Type": "application/json"}, text=json.dumps(data, ensure_ascii=False), json=data)
            elif mock_device and kind == "scroll_find":
                result = dict(found=True, swipes=0, matches=[], simulated=True)
            elif mock_device and kind == "ocr_read":
                result = dict(text="模拟识别文字", lines=[], engine="模拟 OCR", width=0, height=0)
            elif mock_device and kind in {"ocr_find", "ocr_click"}:
                result = dict(text=p["text"], bounds=[0, 0, 0, 0], x=0, y=0, simulated=True)
            elif mock_device and kind.startswith("image_") and kind != "image_branch":
                result = dict(found=kind != "image_wait_gone", count=0, matches=[], x=0, y=0, score=1, simulated=True)
            elif mock_device and kind not in {"start", "end", "set_variable", "compare", "log", "json_parse", "json_extract", "http_request", "delay"}:
                if stop.wait(0.15): raise Cancelled("用户停止任务")
                result = True if kind in {"branch", "ocr_branch", "image_branch"} else "模拟结果（未操作手机）"
            else:
                result = execute_action(kind, p, phone, variables, stop)
            if kind in {"branch", "compare", "ocr_branch", "image_branch"}: port = "yes" if result else "no"
            if kind in {'json_parse', 'json_extract'}:
                validate_bindings(p['bindings'], p['output'])
                # Resolve every path before changing variables; one missing path fails atomically.
                source = result if kind == 'json_parse' else parse_json(p['source'])
                assignments = {row['name']: extract_value(source, row['path'], p.get('missing', 'fail'), p.get('default', '')) for row in p['bindings']}
                variables.update(assignments)
            if "output" in p: variables[p["output"]] = result
            emit(dict(event, status="passed", result=result))
            if kind == "end": return variables
            current = links[current, port]
        except Cancelled:
            emit(dict(event, status="cancelled"))
            raise
        except Exception as exc:
            emit(dict(event, status="failed", error=f"{type(exc).__name__}: {exc}"))
            raise
    raise RuntimeError(f"超过 {max_steps} 步，请检查循环条件")
