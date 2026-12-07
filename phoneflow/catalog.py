"""组件定义同时驱动网页属性面板和执行前校验。"""


def field(key, label, kind="text", default="", **kwargs):
    return dict(key=key, label=label, type=kind, default=default, **kwargs)


def option(key, label, values, default):
    labels = {
        "operator": {"equals": "等于", "not_equals": "不等于", "contains": "包含", "greater": "大于", "less": "小于", "greater_equal": "大于或等于", "less_equal": "小于或等于"},
        "body_type": {"none": "无请求体", "json": "JSON", "form": "表单", "text": "纯文本"},
        "check_status": {"yes": "是", "no": "否"},
        "missing": {"fail": "报错", "default": "使用默认值"},
        "language": {"auto": "自动（系统语言）", "zh-Hans-CN": "简体中文", "en-US": "英语"},
        "match": {"contains": "包含文字", "equals": "整行完全匹配"},
        "color_mode": {"color": "匹配颜色和形状", "gray": "灰度（忽略颜色）"},
        "scale_mode": {"screen": "按参考屏幕尺寸适配", "fixed": "使用模板原始像素"},
        "action": {"click": "单击", "double": "双击", "long": "长按"},
        "target_type": {"element": "控件元素（ID / 文字 / XPath）", "text": "文字（OCR）", "image": "图片模板"},
        "page_direction": {"down": "向下浏览（手指向上滑）", "up": "向上浏览（手指向下滑）", "left": "向左浏览（手指向右滑）", "right": "向右浏览（手指向左滑）"},
    }
    return field(key, label, "select", default, options=values, option_labels=labels.get(key, {}))


SELECTOR = field("selector", "定位控件", "selector", {"text": ""})
TIMEOUT = field("timeout", "等待超时（秒）", "number", 10, min=0.1, max=300)
PACKAGE = field("package", "应用包名", default="com.android.settings", required=True)
VALUE = field("value", "内容（支持 ${变量名}）", "textarea", "")
OUTPUT = field("output", "保存到变量", default="result", required=True)
XY = [field("x", "X 比例（0～1）", "number", 0.5, min=0, max=1),
      field("y", "Y 比例（0～1）", "number", 0.5, min=0, max=1)]
DURATION = field("duration", "持续时间（秒）", "number", 0.5, min=0.05, max=30)
CATALOG = {}


def add(key, label, group, description, fields=(), ports=("next",)):
    CATALOG[key] = dict(type=key, label=label, group=group, description=description,
                        fields=list(fields), ports=list(ports))


add("start", "开始", "流程控制", "每个流程只能有一个开始节点。")
add("end", "结束", "流程控制", "到达此节点，当前手机完成流程。", ports=())
add("delay", "等待时间", "流程控制", "暂停指定秒数，支持立即停止。", [field("seconds", "等待（秒）", "number", 1, min=0, max=3600)])
add("branch", "条件分支", "流程控制", "检查控件是否存在，分别连接存在/不存在的下一步。", [SELECTOR, TIMEOUT], ("yes", "no"))
add("repeat", "计数循环", "流程控制", "循环体末端接回此节点；达到次数后走完成出口。", [field("count", "循环次数", "number", 3, min=1, max=1000)], ("body", "done"))
add("while", "条件循环", "流程控制", "不限制循环次数。每轮先比较变量，满足条件进入循环体，不满足走完成；循环体末端接回此节点。", [
    field("left", "变量值（填 ${变量名}）", default="${result}", required=True),
    option("operator", "继续循环的条件", ["equals", "not_equals", "contains", "greater", "less", "greater_equal", "less_equal"], "equals"),
    field("right", "比较值", default="继续"),
    field("interval", "每轮检查间隔（秒）", "number", .2, min=.05, max=3600),
], ("body", "done"))
add("set_variable", "设置变量", "流程控制", "变量按手机隔离，可用 ${serial} 获取当前序列号。", [OUTPUT, VALUE])
add("compare", "变量判断", "流程控制", "比较变量内容并选择分支。", [field("left", "左值", default="${result}"), option("operator", "比较", ["equals", "not_equals", "contains", "greater", "less"], "equals"), field("right", "右值")], ("yes", "no"))
add("log", "记录日志", "流程控制", "将指定文字写入运行日志。", [VALUE])
add("click", "点击控件", "控件操作", "等待控件出现后点击。", [SELECTOR, TIMEOUT])
add("optional_click", "可选点击", "控件操作", "有控件就点击，不存在则继续。", [SELECTOR, TIMEOUT])
add("long_click", "长按控件", "控件操作", "等待控件出现后长按。", [SELECTOR, TIMEOUT, DURATION])
add("input", "填写文字", "控件操作", "定位输入框并替换现有文字。", [SELECTOR, TIMEOUT, VALUE])
add("clear_text", "清空输入框", "控件操作", "清空指定输入框。", [SELECTOR, TIMEOUT])
add("read_text", "读取文字", "控件操作", "读取控件文字并保存到变量。", [SELECTOR, TIMEOUT, OUTPUT])
add("wait_element", "等待出现", "控件操作", "等待控件出现，超时则失败。", [SELECTOR, TIMEOUT])
add("wait_gone", "等待消失", "控件操作", "等待控件消失，超时则失败。", [SELECTOR, TIMEOUT])
add("assert_exists", "检查控件", "控件操作", "断言控件存在，否则终止该手机流程。", [SELECTOR, TIMEOUT])
add("scroll_to", "滚动找控件", "控件操作", "按方向滚动，直到目标出现或超过次数。", [SELECTOR, option("direction", "方向", ["up", "down", "left", "right"], "up"), field("max_swipes", "最多滑动次数", "number", 8, min=1, max=100)])
for key, label in [("tap", "坐标点击"), ("double_tap", "坐标双击"), ("hold", "坐标长按")]:
    add(key, label, "手势与按键", "使用屏幕比例坐标，适配不同分辨率。", XY + ([DURATION] if key == "hold" else []))
add("swipe", "方向滑动", "手势与按键", "按屏幕比例滑动。", [option("direction", "方向", ["up", "down", "left", "right"], "up"), field("scale", "滑动距离比例", "number", 0.8, min=0.1, max=1)])
for key, label in [("swipe_points", "两点滑动"), ("drag", "拖动")]:
    add(key, label, "手势与按键", "从起点移动到终点，坐标为屏幕比例。", [field(k, label, "number", default, min=0, max=1) for k, label, default in [("x1", "起点 X", 0.5), ("y1", "起点 Y", 0.8), ("x2", "终点 X", 0.5), ("y2", "终点 Y", 0.2)]] + [DURATION])
add("press", "系统按键", "手势与按键", "返回、桌面、最近任务、音量等按键。", [option("key", "按键", ["back", "home", "recent", "enter", "delete", "search", "menu", "volume_up", "volume_down", "volume_mute", "power"], "back")])
add("send_keys", "向焦点输入", "手势与按键", "直接向当前已获得焦点的输入框输入文字。", [VALUE])
for key, label, desc in [("app_start", "启动应用", "启动应用并等待进入前台。"), ("app_stop", "停止应用", "强制停止指定应用。"), ("app_clear", "清除应用数据", "清除指定应用的全部本地数据，包含登录状态。")]:
    add(key, label, "应用与设备", desc, [PACKAGE] + ([TIMEOUT] if key == "app_start" else []))
add("app_current", "读取当前应用", "应用与设备", "将当前包名和 Activity 信息写入变量。", [OUTPUT])
add("wait_activity", "等待页面", "应用与设备", "等待指定 Activity 出现。", [field("activity", "Activity 名称", required=True), TIMEOUT])
for key, label, desc in [("screen_on", "点亮屏幕", "点亮屏幕。"), ("screen_off", "关闭屏幕", "关闭屏幕。"), ("unlock", "唤醒并上滑", "唤醒并尝试上滑解锁，不绕过密码。"), ("open_notification", "展开通知栏", "打开系统通知栏。"), ("open_quick_settings", "展开快捷设置", "打开系统快捷设置。")]:
    add(key, label, "应用与设备", desc)
add("orientation", "屏幕方向", "应用与设备", "设置手机屏幕方向。", [option("orientation", "方向", ["natural", "left", "right", "upsidedown"], "natural")])
add("device_info", "读取设备信息", "应用与设备", "读取设备信息并保存到变量。", [OUTPUT])
add("clipboard_set", "写入剪贴板", "数据与调试", "设置手机剪贴板内容。", [VALUE])
add("clipboard_get", "读取剪贴板", "数据与调试", "读取剪贴板；设备可能需要启用 uiautomator 输入法。", [OUTPUT])
add("screenshot", "保存截图", "数据与调试", "将截图保存到本次任务产物目录。", [field("filename", "文件名", default="screen.png", required=True)])
add("dump_ui", "保存控件结构", "数据与调试", "保存当前页面 XML。", [field("filename", "文件名", default="hierarchy.xml", required=True)])
add("shell", "ADB Shell", "数据与调试", "高级组件：在手机上执行 shell 命令，并保存输出；非零退出码视为失败。", [field("command", "Android shell 命令", "textarea", "getprop ro.product.model", required=True), TIMEOUT, OUTPUT])

add("http_request", "HTTP 请求", "接口与数据", "由电脑发起请求，每台手机分别执行。返回 status、headers、text、json；不会自动重试。", [
    option("method", "请求方法", ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"], "GET"),
    field("url", "接口地址（支持变量）", default="https://example.com/api", required=True),
    field("query", "查询参数（JSON 对象）", "textarea", "{}"),
    field("headers", "请求头（JSON 对象）", "textarea", "{}"),
    option("body_type", "请求体类型", ["none", "json", "form", "text"], "none"),
    field("body", "请求体（JSON / 表单填 JSON）", "textarea", "{}"),
    TIMEOUT,
    option("check_status", "非 2xx 状态视为失败", ["yes", "no"], "yes"),
    field("mock_json", "模拟响应 JSON（仅模拟模式使用）", "textarea", '{"data":{"value":"模拟数据"}}'),
    field("output", "保存到变量", default="response", required=True),
])
add("json_parse", "解析 JSON", "接口与数据", "把 JSON 文本转换为对象或数组；无效 JSON 会明确报错。", [
    field("source", "JSON 文本（可填 ${变量名}）", "textarea", '{"data":{"value":"示例"}}', required=True), OUTPUT,
    field("bindings", "同时保存多个变量", "bindings", []),
])
add("json_extract", "提取 JSON 字段", "接口与数据", "支持 json.data.items[0].name；留空提取整个对象。不支持通配符或表达式。", [
    field("source", "源数据（变量或 JSON）", "textarea", "${response}", required=True),
    field("path", "字段路径", default="json.data.value"),
    option("missing", "字段不存在时", ["fail", "default"], "fail"),
    field("default", "缺失时的默认值", default=""), OUTPUT,
    field("bindings", "同时保存多个变量（路径相对源数据）", "bindings", []),
])

OCR_LANGUAGE = option("language", "识别语言", ["auto", "zh-Hans-CN", "en-US"], "auto")
OCR_TIMEOUT = field("timeout", "识别 / 查找超时（秒）", "number", 30, min=1, max=300)
OCR_TARGET = [field("text", "目标文字（支持变量）", default="确定", required=True),
              option("match", "匹配方式（忽略空白及大小写）", ["contains", "equals"], "contains")]
add("ocr_read", "OCR 识别屏幕", "文字识别 OCR", "使用本机 Windows OCR 识别手机截图，返回 text、lines、words 和坐标。无需手机控件树。", [
    OCR_LANGUAGE, OCR_TIMEOUT, field("output", "保存到变量", default="ocr_result", required=True)])
for kind, label, description in [
    ("ocr_find", "OCR 查找文字", "重复截图直到发现文字；返回文字、边界和中心坐标。"),
    ("ocr_click", "OCR 点击文字", "识别并点击目标文字的中心，未找到时失败。相同文字可指定序号。")]:
    add(kind, label, "文字识别 OCR", description, [OCR_LANGUAGE, *OCR_TARGET,
        field("index", "第几个匹配（从 0 开始）", "number", 0, min=0, max=1000), OCR_TIMEOUT, OUTPUT])
add("ocr_branch", "OCR 文字分支", "文字识别 OCR", "在超时内找到文字走“存在”，否则走“不存在”；引擎故障会报错。", [OCR_LANGUAGE, *OCR_TARGET, OCR_TIMEOUT], ("yes", "no"))

IMAGE_FIELDS = [
    field("template", "图片模板", "template", "", required=True),
    field("threshold", "最低相似度（0～1，越高越严格）", "number", .90, min=.5, max=1),
    option("color_mode", "匹配方式", ["color", "gray"], "color"),
    option("scale_mode", "分辨率适配", ["screen", "fixed"], "screen"),
    field("scale_min", "缩放下限", "number", .9, min=.25, max=3),
    field("scale_max", "缩放上限", "number", 1.1, min=.25, max=3),
    field("scale_steps", "缩放采样数", "number", 5, min=1, max=13),
    field("left", "搜索区域：左（屏幕比例）", "number", 0, min=0, max=1),
    field("top", "搜索区域：上（屏幕比例）", "number", 0, min=0, max=1),
    field("right", "搜索区域：右（屏幕比例）", "number", 1, min=0, max=1),
    field("bottom", "搜索区域：下（屏幕比例）", "number", 1, min=0, max=1),
    TIMEOUT,
]
IMAGE_INDEX = field("index", "选择第几个匹配（从 0 开始，按上下左右排序）", "number", 0, min=0, max=19)
for kind, label, description in [
    ("image_find", "图片查找", "识别当前屏幕的图标/图片，返回相似度、边界、中心坐标和匹配列表。"),
    ("image_wait", "等待图片出现", "在超时内反复截图查找，找到后继续。")]:
    add(kind, label, "图标与图片", description, [*IMAGE_FIELDS, IMAGE_INDEX, OUTPUT])
add("image_click", "图片点击", "图标与图片", "查找模板图片并点击匹配中心，支持重复图标、双击、长按和点击偏移。", [
    *IMAGE_FIELDS, IMAGE_INDEX, option("action", "操作", ["click", "double", "long"], "click"),
    field("offset_x", "点击 X 偏移（像素）", "number", 0, min=-8192, max=8192),
    field("offset_y", "点击 Y 偏移（像素）", "number", 0, min=-8192, max=8192), DURATION, OUTPUT])
add("image_wait_gone", "等待图片消失", "图标与图片", "等待屏幕指定区域不再出现模板图片，超时则失败。", [*IMAGE_FIELDS, OUTPUT])
add("image_branch", "图片条件分支", "图标与图片", "超时内找到图片走“存在”，否则走“不存在”；模板缺失和识别错误会报错。", IMAGE_FIELDS, ("yes", "no"))

add("scroll_find", "滑动查找文字或图片", "图标与图片", "先检查当前页，再逐次滑动并识别；找到立即停止，不点击目标。达到最大次数仍未找到则报错。", [
    option("target_type", "查找目标类型", ["element", "text", "image"], "text"),
    dict(SELECTOR, default={"resourceId": ""}, target_type="element"),
    *[dict(f, target_type="text") for f in [OCR_LANGUAGE, *OCR_TARGET]],
    *[dict(f, target_type="image") if f["key"] not in {"left", "top", "right", "bottom"} else dict(f) for f in IMAGE_FIELDS if f["key"] != "timeout"],
    option("page_direction", "页面浏览方向", ["down", "up", "left", "right"], "down"),
    field("max_swipes", "最多滑动次数", "number", 15, min=0, max=100),
    field("swipe_x", "滑动位置 X（屏幕比例）", "number", .5, min=.05, max=.95),
    field("swipe_top", "滑动上边界（屏幕比例）", "number", .25, min=.05, max=.95),
    field("swipe_bottom", "滑动下边界（屏幕比例）", "number", .75, min=.05, max=.95),
    field("swipe_y", "左右滑动位置 Y（屏幕比例）", "number", .5, min=.05, max=.95),
    field("swipe_left", "左右滑动左边界（屏幕比例）", "number", .25, min=.05, max=.95),
    field("swipe_right", "左右滑动右边界（屏幕比例）", "number", .75, min=.05, max=.95),
    field("duration", "每次滑动时长（秒）", "number", .5, min=.1, max=3),
    field("settle", "滑动后等待页面稳定（秒）", "number", 1, min=.1, max=30),
    field("timeout", "每次 OCR 识别超时（秒）", "number", 30, min=1, max=120, target_type="text"), OUTPUT,
])
