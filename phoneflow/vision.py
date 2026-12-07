"""本地图标模板匹配；返回手机原始坐标，所有点击均显式执行。"""
import time

from PIL import Image, ImageDraw

from .templates import decode_image


def validate_visual(params):
    if not (0 <= params["left"] < params["right"] <= 1 and 0 <= params["top"] < params["bottom"] <= 1):
        raise ValueError("搜索区域需满足 左 < 右、上 < 下，数值范围 0～1")
    if params["scale_min"] > params["scale_max"]:
        raise ValueError("缩放下限不能大于上限")


def overlap(a, b):
    ax, ay, ar, ab = a
    bx, by, br, bb = b
    area = max(0, min(ar, br) - max(ax, bx)) * max(0, min(ab, bb) - max(ay, by))
    return area / max(1, min((ar-ax)*(ab-ay), (br-bx)*(bb-by)))


def match_image(screen, template, params, stop=None):
    import cv2
    import numpy as np
    validate_visual(params)
    if max(screen.size) > 8192 or screen.width * screen.height > 24_000_000:
        raise ValueError("截图过大，无法进行图像匹配")
    width, height = screen.size
    left, top = int(params["left"]*width), int(params["top"]*height)
    right, bottom = int(params["right"]*width), int(params["bottom"]*height)
    if right-left < 6 or bottom-top < 6: raise ValueError("搜索区域过小")
    crop = screen.crop((left, top, right, bottom)).convert("RGB")
    # 限制工作图尺寸；模板和搜索图一起缩放，最后统一还原原始坐标。
    work_scale = min(1, 1600 / max(crop.size))
    work_w, work_h = max(1, round(crop.width*work_scale)), max(1, round(crop.height*work_scale))
    source = np.asarray(crop.resize((work_w, work_h), Image.Resampling.LANCZOS))
    source = np.ascontiguousarray(source)
    if params["color_mode"] == "gray": source = cv2.cvtColor(source, cv2.COLOR_RGB2GRAY)
    original = decode_image(template["image"])
    base = 1.0
    if params["scale_mode"] == "screen" and template.get("reference"):
        rw, rh = template["reference"]
        base = min(width/rw, height/rh)
    scales = np.linspace(params["scale_min"], params["scale_max"], int(params["scale_steps"])).tolist()
    if params["scale_min"] <= 1 <= params["scale_max"]: scales.append(1.0)
    candidates, best_score, sizes = [], 0.0, set()
    for scale in sorted(set(scales)):
        if stop is not None and stop.is_set(): raise InterruptedError("图像匹配已停止")
        tw, th = round(original.width*base*scale*work_scale), round(original.height*base*scale*work_scale)
        if min(tw, th) < 4 or tw > work_w or th > work_h or (tw, th) in sizes: continue
        sizes.add((tw, th))
        rgba = np.asarray(original.resize((tw, th), Image.Resampling.LANCZOS))
        # 仅将完全不透明/大部分不透明像素作为模板；透明背景不参与比较。
        mask = (rgba[:, :, 3] >= 128).astype(np.uint8)*255
        valid = mask > 0
        if np.count_nonzero(valid) < 8: continue
        target = np.ascontiguousarray(rgba[:, :, :3])
        if params["color_mode"] == "gray": target = cv2.cvtColor(target, cv2.COLOR_RGB2GRAY)
        channels = 1 if target.ndim == 2 else 3
        squared = cv2.matchTemplate(source, target, cv2.TM_SQDIFF, mask=mask)
        denominator = np.count_nonzero(valid)*channels*255.0**2
        scores = 1-np.sqrt(np.maximum(squared, 0)/denominator)
        # 颜色相近的空白背景不能冒充有纹理的图标；兼顾透明和平色模板。
        spread = np.var(target[valid].astype(np.float32), axis=0).mean()
        if spread > 4:
            correlation = cv2.matchTemplate(source, target, cv2.TM_CCOEFF_NORMED, mask=mask)
            correlation = np.nan_to_num(correlation, nan=-1.0, posinf=-1.0, neginf=-1.0)
            scores = np.minimum(scores, np.clip(correlation, -1, 1))
        scores = np.nan_to_num(scores, nan=-1.0, posinf=-1.0, neginf=-1.0)
        best_score = max(best_score, float(np.max(scores)))
        for _ in range(40):
            _, score, _, point = cv2.minMaxLoc(scores)
            if score < params["threshold"]: break
            x, y = point
            sx, sy = crop.width/work_w, crop.height/work_h
            bounds = [round(left+x*sx), round(top+y*sy), round(left+(x+tw)*sx), round(top+(y+th)*sy)]
            candidates.append(dict(bounds=bounds, x=round((bounds[0]+bounds[2])/2), y=round((bounds[1]+bounds[3])/2),
                                   score=round(float(score), 5), scale=round(base*scale, 4)))
            # 抑制同一个图标周围的重复峰值。
            scores[max(0,y-th//2):y+th//2+1, max(0,x-tw//2):x+tw//2+1] = -1
    if not sizes: raise ValueError("所有缩放尺寸都超出搜索区域或太小，请调整模板和缩放范围")
    matches = []
    for item in sorted(candidates, key=lambda m: -m["score"]):
        if all(overlap(item["bounds"], other["bounds"]) < .35 for other in matches): matches.append(item)
        if len(matches) == 20: break
    matches.sort(key=lambda m: (m["bounds"][1], m["bounds"][0]))
    return dict(found=bool(matches), count=len(matches), matches=matches, best_score=round(max(0, best_score), 5),
                width=width, height=height, region=[left, top, right, bottom])


def annotated_image(screen, result):
    image = screen.convert("RGB").copy()
    draw = ImageDraw.Draw(image)
    draw.rectangle(result["region"], outline="#d5a535", width=2)
    for index, item in enumerate(result["matches"]):
        draw.rectangle(item["bounds"], outline="#11ad70", width=3)
        draw.text((item["bounds"][0], max(0, item["bounds"][1]-14)), f"{index}: {item['score']:.3f}", fill="#11ad70")
        draw.ellipse((item["x"]-3, item["y"]-3, item["x"]+3, item["y"]+3), fill="#e85959")
    return image


def execute_visual(kind, p, phone, stop, cancelled_error):
    template = phone.template_store.get(p["template"])
    deadline = time.monotonic()+p["timeout"]
    while True:
        if stop.is_set(): raise cancelled_error("用户停止任务")
        screen = phone.raw.screenshot()
        if stop.is_set(): raise cancelled_error("用户停止任务")
        try:
            result = match_image(screen, template, p, stop)
        except InterruptedError as exc:
            raise cancelled_error("用户停止任务") from exc
        annotated_image(screen, result).save(phone.output / "image-match.png")
        if stop.is_set(): raise cancelled_error("用户停止任务")
        matches = result["matches"]
        if kind == "image_wait_gone" and not matches: return result
        if kind != "image_wait_gone" and len(matches) > int(p.get("index", 0)):
            if kind == "image_branch": return True
            target = matches[int(p.get("index", 0))]
            result.update(target)
            if kind == "image_click":
                x, y = target["x"]+p["offset_x"], target["y"]+p["offset_y"]
                if not (0 <= x < screen.width and 0 <= y < screen.height): raise ValueError("点击偏移超出屏幕，已取消点击")
                if p["action"] == "double": phone.raw.double_click(int(x), int(y))
                elif p["action"] == "long": phone.raw.long_click(int(x), int(y), duration=p["duration"])
                else: phone.raw.click(int(x), int(y))
                result.update(click_x=int(x), click_y=int(y))
            return result
        if time.monotonic() >= deadline:
            if kind == "image_branch": return False
            raise TimeoutError(f"图片{'仍未消失' if kind == 'image_wait_gone' else '未匹配'}，最佳相似度 {result['best_score']:.3f}")
        if stop.wait(min(.5, max(0, deadline-time.monotonic()))): raise cancelled_error("用户停止任务")
