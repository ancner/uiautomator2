"""可携带的、不可变的图片模板资源。"""
import base64
import hashlib
import io
import json
from pathlib import Path
import re

from PIL import Image, ImageOps


def decode_image(data):
    if not isinstance(data, str) or len(data) > 12_000_000:
        raise ValueError("图片数据无效或超过大小限制")
    if not re.match(r"^data:image/(png|jpeg|webp);base64,", data):
        raise ValueError("支持 PNG、JPEG、WebP 图片")
    try:
        raw = base64.b64decode(data.split(",", 1)[1], validate=True)
        image = Image.open(io.BytesIO(raw))
        if image.width * image.height > 24_000_000 or max(image.size) > 8192:
            raise ValueError("图片不能超过 2400 万像素或单边 8192 像素")
        image.load()
        return ImageOps.exif_transpose(image).convert("RGBA")
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError("无法读取图片") from exc


def encode_image(image):
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    return "data:image/png;base64," + base64.b64encode(stream.getvalue()).decode()


class TemplateStore:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, template_id):
        if not isinstance(template_id, str) or not re.fullmatch(r"[0-9a-f]{32}", template_id):
            raise ValueError("模板 ID 无效，请重新选择图片模板")
        return self.root / (template_id + ".json")

    def get(self, template_id):
        path = self.path(template_id)
        if not path.is_file(): raise ValueError("图片模板不存在，请导入包含模板的流程或重新选择图片")
        return json.loads(path.read_text(encoding="utf-8"))

    def save(self, payload, expected_id=None):
        image = decode_image(payload.get("image"))
        if not 6 <= image.width <= 1600 or not 6 <= image.height <= 1600:
            raise ValueError("模板每边应为 6～1600 像素，请裁剪出图标区域")
        if not image.getchannel("A").getbbox(): raise ValueError("不能使用完全透明的模板")
        reference = payload.get("reference", [])
        if reference and (not isinstance(reference, list) or len(reference) != 2 or any(type(x) is not int or not 1 <= x <= 8192 for x in reference)):
            raise ValueError("参考屏幕尺寸无效")
        name = payload.get("name", "未命名图标")
        if not isinstance(name, str) or not name.strip() or len(name) > 100: raise ValueError("模板名称需要 1～100 个字符")
        image_data = encode_image(image)
        template_id = hashlib.sha256((image_data + json.dumps(reference)).encode()).hexdigest()[:32]
        if expected_id is not None and template_id != expected_id: raise ValueError("模板内容与 ID 不符，不能替换已有资源")
        value = dict(id=template_id, name=name.strip(), image=image_data, reference=reference,
                     width=image.width, height=image.height)
        path = self.path(template_id)
        # 内容寻址，已有资源不会被另一个流程重命名或覆盖。
        if not path.exists():
            from uuid import uuid4
            temp = path.with_suffix("." + uuid4().hex + ".tmp")
            temp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
            temp.replace(path)
        return self.get(template_id)

    def list(self):
        return [{k: v for k, v in json.loads(p.read_text(encoding="utf-8")).items() if k != "image"}
                for p in self.root.glob("*.json")]

    @staticmethod
    def references(graph):
        return {node.get("params", {}).get("template", "") for node in graph.get("nodes", [])
                if node.get("type", "").startswith("image_") or (node.get("type") == "scroll_find" and node.get("params", {}).get("target_type") == "image")}

    def bundle(self, graph):
        return {key: self.get(key) for key in self.references(graph) if key}

    def import_bundle(self, assets):
        if not isinstance(assets, dict) or len(assets) > 100: raise ValueError("模板包格式无效或超过 100 张")
        for key, value in assets.items():
            self.path(key)
            self.save(value, expected_id=key)


def demo_scene():
    from PIL import ImageDraw
    screen = Image.new("RGB", (640, 760), "#eef3f6")
    draw = ImageDraw.Draw(screen)
    draw.rectangle((0, 0, 640, 100), fill="#193e35")
    draw.text((32, 34), "PHONEFLOW / IMAGE MATCH DEMO", fill="white")
    icon = Image.new("RGBA", (72, 72), "white")
    pen = ImageDraw.Draw(icon)
    pen.rounded_rectangle((6, 6, 66, 66), radius=15, fill="#198467")
    pen.polygon([(27, 19), (27, 53), (52, 36)], fill="white")
    pen.ellipse((52, 4, 68, 20), fill="#f4b749")
    for x, y in [(80, 170), (320, 360), (470, 600)]:
        draw.rounded_rectangle((x-18, y-18, x+90, y+90), radius=15, fill="white")
        screen.paste(icon, (x, y))
    return screen, icon
