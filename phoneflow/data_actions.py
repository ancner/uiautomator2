"""HTTP 与数据组件。网络只在真实执行模式由用户配置的节点发起。"""
import json
import re
import time
from urllib.parse import urlparse

import requests


MAX_RESPONSE_BYTES = 2 * 1024 * 1024


def parse_json(source):
    try:
        return json.loads(source)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"JSON 解析失败：{exc}") from exc


def extract_json(source, path, missing="fail", default=""):
    value = parse_json(source)
    return extract_value(value, path, missing, default)


def extract_value(value, path, missing="fail", default=""):
    if not path.strip(): return value
    # JSON Pointer 可以访问包含点号、方括号等特殊字符的键。
    if path.startswith("/"):
        parts = [part.replace("~1", "/").replace("~0", "~") for part in path[1:].split("/")]
    else:
        if not re.fullmatch(r"(?:[^.\[\]]+|\[\d+\])(?:\.[^.\[\]]+|\[\d+\])*", path):
            raise ValueError("字段路径格式无效，请使用 data.items[0].name 或 /data/items/0/name")
        parts = re.findall(r"[^.\[\]]+", path)
    try:
        for part in parts:
            if isinstance(value, list):
                if not part.isdecimal(): raise KeyError(part)
                value = value[int(part)]
            elif isinstance(value, dict): value = value[part]
            else: raise KeyError(part)
        return value
    except (KeyError, IndexError):
        if missing == "default": return default
        raise ValueError(f"JSON 字段不存在：{path}") from None


def validate_bindings(bindings, output):
    if not isinstance(bindings, list) or len(bindings) > 100:
        raise ValueError('多变量映射必须为列表，最多 100 项')
    names = {output, 'serial'}
    for row in bindings:
        if not isinstance(row, dict) or set(row) != {'name', 'path'}:
            raise ValueError('每项变量映射需要 name 和 path')
        name, path = row['name'], row['path']
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z_]\w{0,63}', name):
            raise ValueError('映射变量名无效')
        if name in names: raise ValueError('映射变量名不能重复，也不能与完整结果变量或 serial 相同')
        if not isinstance(path, str): raise ValueError('字段路径必须为文字')
        names.add(name)


def json_template(text, variables, resolve):
    # 先解析结构再替换值，变量里的引号、换行不会破坏 JSON。
    if re.fullmatch(r"\$\{[A-Za-z_]\w*\}", text.strip()):
        return parse_json(resolve(text.strip(), variables))
    return resolve(parse_json(text), variables)


def prepare_http(params, variables, resolve):
    p = dict(params)
    p["url"] = resolve(p["url"], variables)
    for key in ("query", "headers"):
        p[key] = json_template(p[key], variables, resolve)
        if not isinstance(p[key], dict): raise ValueError(f"{key} 必须是 JSON 对象")
    if not all(isinstance(v, str) for v in p["headers"].values()):
        raise ValueError("请求头的值必须是字符串")
    if p["body_type"] in {"json", "form"}:
        p["body"] = json_template(p["body"], variables, resolve)
        if p["body_type"] == "form" and not isinstance(p["body"], dict): raise ValueError("表单请求体必须是 JSON 对象")
    elif p["body_type"] == "text": p["body"] = resolve(p["body"], variables)
    return p


def http_request(p, stop, cancelled_error):
    parsed = urlparse(p["url"])
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("接口地址必须是完整的 http:// 或 https:// URL")
    if parsed.username or parsed.password:
        raise ValueError("请在请求头中配置认证信息，不要将账号密码写在 URL 中")
    if stop.is_set(): raise cancelled_error("用户停止任务")
    kwargs = dict(params=p["query"], headers=p["headers"], timeout=p["timeout"], stream=True)
    if p["body_type"] == "json":
        # requests 的 json=None 表示无请求体，显式编码以保留合法的 JSON null。
        kwargs["data"] = json.dumps(p["body"], ensure_ascii=False).encode("utf-8")
        if not any(key.lower() == "content-type" for key in p["headers"]):
            kwargs["headers"] = {**p["headers"], "Content-Type": "application/json"}
    elif p["body_type"] in {"form", "text"}: kwargs["data"] = p["body"].encode("utf-8") if p["body_type"] == "text" else p["body"]
    started = time.monotonic()
    # 不读取电脑 .netrc 的隐式凭据。重定向不自动跟随，避免重发用户配置的认证头。
    with requests.Session() as session:
        session.trust_env = False
        with session.request(p["method"], p["url"], allow_redirects=False, **kwargs) as response:
            chunks, size = [], 0
            for chunk in response.iter_content(8192):
                if stop.is_set(): raise cancelled_error("用户停止任务")
                if time.monotonic() - started > p["timeout"]: raise TimeoutError("HTTP 请求超过时限")
                size += len(chunk)
                if size > MAX_RESPONSE_BYTES: raise ValueError("HTTP 响应超过 2 MiB，暂不支持文件下载")
                chunks.append(chunk)
            raw = b"".join(chunks)
            encoding = response.encoding if "charset=" in response.headers.get("Content-Type", "").lower() else "utf-8"
            text = raw.decode(encoding or "utf-8", errors="replace")
            try: data = json.loads(raw)
            except (ValueError, UnicodeDecodeError): data = None
            result = dict(status=response.status_code, headers=dict(response.headers), text=text, json=data)
            if p["check_status"] == "yes" and not 200 <= response.status_code < 300:
                raise ValueError(f"HTTP 返回状态码 {response.status_code}；如需判断错误响应，请关闭状态检查")
            return result
