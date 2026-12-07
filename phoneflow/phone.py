from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import time


class Phone:
    """每台设备独立实例。raw 可访问全部 uiautomator2 能力。"""

    def __init__(self, raw, serial: str, output: Path, timeout: float = 10):
        self.raw = raw
        self.serial = serial
        self.output = output
        self.timeout = timeout
        self.template_store = None
        self.steps = []
        self.output.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def step(self, name: str):
        record = {"name": name, "started_at": datetime.now(timezone.utc).isoformat()}
        self.steps.append(record)
        started = time.monotonic()
        try:
            yield
        except Exception as exc:
            record.update(status="failed", error=f"{type(exc).__name__}: {exc}")
            raise
        else:
            record["status"] = "passed"
        finally:
            record["seconds"] = round(time.monotonic() - started, 3)

    def _element(self, selector):
        if not selector:
            raise ValueError("必须指定定位条件，例如 text='设置' 或 resourceId='包名:id/name'")
        if "xpath" in selector:
            if len(selector) != 1:
                raise ValueError("xpath 不能与其他定位条件混用")
            return self.raw.xpath(selector["xpath"])
        return self.raw(**selector)

    def click(self, *, timeout=None, **selector):
        with self.step("点击控件"):
            self._element(selector).click(timeout=self.timeout if timeout is None else timeout)

    def exists(self, *, timeout=0, **selector):
        element = self._element(selector)
        # XPath.wait(0) 会使用上游默认超时，必须显式采用即时查询。
        return bool(element.exists) if timeout == 0 else bool(element.wait(timeout=timeout))

    def click_if_exists(self, *, timeout=1, **selector):
        if not self.exists(timeout=timeout, **selector):
            return False
        self.click(**selector)
        return True

    def wait(self, *, timeout=None, **selector):
        with self.step("等待控件"):
            if not self.exists(timeout=self.timeout if timeout is None else timeout, **selector):
                raise TimeoutError("等待目标控件超时")

    def input(self, value: str, *, timeout=None, **selector):
        with self.step("填写输入框"):
            element = self._element(selector)
            if not element.wait(timeout=self.timeout if timeout is None else timeout):
                raise TimeoutError("等待输入框超时")
            element.set_text(value)

    def text(self, **selector):
        with self.step("读取控件文字"):
            element = self._element(selector)
            if not element.wait(timeout=self.timeout):
                raise TimeoutError("等待读取控件超时")
            return element.get_text()

    def start(self, package: str):
        with self.step(f"启动 {package}"):
            self.raw.app_start(package)
            if not self.raw.app_wait(package, timeout=self.timeout, front=True):
                raise TimeoutError(f"应用未在规定时间进入前台：{package}")

    def press(self, key="back"):
        with self.step(f"按键 {key}"):
            self.raw.press(key)

    def swipe(self, direction="up", scale=0.8):
        with self.step(f"滑动 {direction}"):
            self.raw.swipe_ext(direction, scale=scale)

    def sleep(self, seconds: float):
        time.sleep(seconds)

    def screenshot(self, name="screen.png"):
        # 只允许当前设备目录内的文件名，避免串写其他设备产物。
        if Path(name).name != name or "/" in name or "\\" in name or ":" in name:
            raise ValueError("截图名称必须是单个文件名")
        path = self.output / name
        self.raw.screenshot(str(path))
        return path

    def retry(self, action, *, attempts=3, delay=1, exceptions=(TimeoutError,)):
        """仅对调用者明确指定的操作重试，不会自动重跑整个流程。"""
        if attempts < 1:
            raise ValueError("attempts 必须 >= 1")
        for index in range(attempts):
            try:
                return action()
            except exceptions:
                if index + 1 == attempts:
                    raise
                time.sleep(delay)
