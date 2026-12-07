"""使用系统已有 Windows OCR，不自动安装引擎或语言包。"""
import json
import os
from pathlib import Path
import re
import subprocess
import time


def recognize(phone, language="auto", timeout=30, *, original=None):
    if os.name != "nt":
        raise RuntimeError("当前 OCR 对接 Windows 内置引擎；此系统未配置识别引擎")
    if original is None:
        original = phone.raw.screenshot()
    width, height = original.size
    image = original.convert("RGB")
    # Windows OCR 的输入尺寸有限；识别后将坐标映射回手机原图。
    image.thumbnail((3200, 3200))
    path = (phone.output / "ocr-source.png").resolve()
    image.save(path)
    command = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
               str(Path(__file__).with_name("windows_ocr.ps1")), "-ImagePath", str(path), "-Language", language]
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired as exc:
        raise TimeoutError("OCR 识别超时") from exc
    if result.returncode:
        raise RuntimeError("Windows OCR 识别失败：" + result.stderr.strip()[-1500:])
    try:
        data = json.loads(result.stdout.lstrip("\ufeff"))
    except ValueError as exc:
        raise RuntimeError("Windows OCR 返回了无效数据") from exc
    scale_x, scale_y = width / image.width, height / image.height
    for line in data["lines"]:
        for word in line["words"]:
            x1, y1, x2, y2 = word["bounds"]
            word["bounds"] = [round(x1 * scale_x), round(y1 * scale_y), round(x2 * scale_x), round(y2 * scale_y)]
        line["bounds"] = union_bounds(line["words"])
    data.update(width=width, height=height, screenshot=path.name)
    return data


def union_bounds(words):
    if not words: return [0, 0, 0, 0]
    return [min(w["bounds"][0] for w in words), min(w["bounds"][1] for w in words),
            max(w["bounds"][2] for w in words), max(w["bounds"][3] for w in words)]


def find_text(data, text, match="contains"):
    normalize = lambda value: re.sub(r"\s+", "", value).casefold()
    target = normalize(text)
    if not target: raise ValueError("OCR 目标文字不能为空")
    matches = []
    for line in data["lines"]:
        spans, content = [], ""
        for word in line["words"]:
            start = len(content)
            content += normalize(word["text"])
            spans.append((start, len(content), word))
        if match == "equals" and content != target: continue
        offset = 0
        while True:
            position = content.find(target, offset)
            if position < 0: break
            words = [word for start, end, word in spans if start < position + len(target) and end > position]
            bounds = union_bounds(words)
            matches.append(dict(text=text, line_text=line["text"], bounds=bounds,
                                x=round((bounds[0] + bounds[2]) / 2), y=round((bounds[1] + bounds[3]) / 2)))
            offset = position + len(target)
            if match == "equals": break
    return matches


def execute_ocr(kind, p, phone, stop, cancelled_error):
    deadline = time.monotonic() + p["timeout"]
    seen_frame = False
    while True:
        if stop.is_set(): raise cancelled_error("用户停止任务")
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            if kind == "ocr_branch": return False
            raise TimeoutError("OCR 查找文字超时")
        try:
            data = recognize(phone, p["language"], remaining)
        except TimeoutError:
            # 已成功读取过页面但未匹配，最后一轮耗尽等待时间应走“不存在”。
            if kind == "ocr_branch" and seen_frame and time.monotonic() >= deadline:
                return False
            raise
        seen_frame = True
        if stop.is_set(): raise cancelled_error("用户停止任务")
        if kind == "ocr_read": return data
        found = find_text(data, p["text"], p["match"])
        index = int(p.get("index", 0))
        if len(found) > index:
            if kind == "ocr_branch": return True
            result = found[index]
            if kind == "ocr_click":
                phone.raw.click(result["x"], result["y"])
            return result
        if time.monotonic() >= deadline:
            if kind == "ocr_branch": return False
            raise TimeoutError(f"OCR 未找到文字：{p['text']}")
        if stop.wait(min(.5, max(0, deadline - time.monotonic()))):
            raise cancelled_error("用户停止任务")
