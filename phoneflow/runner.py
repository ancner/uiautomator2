from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import time
import traceback
from uuid import uuid4

from .phone import Phone


def load_flow(path):
    path = Path(path).resolve()
    if not path.is_file():
        raise ValueError(f"流程文件不存在：{path}")
    spec = importlib.util.spec_from_file_location(f"flow_{uuid4().hex}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    if not callable(getattr(module, "run", None)):
        raise ValueError("流程文件需要定义 run(phone) 函数")
    return module.run


def device_folder(serial):
    safe = re.sub(r"[^a-zA-Z0-9_-]", "_", serial)[:64]
    return f"device_{safe}_{hashlib.sha256(serial.encode()).hexdigest()[:10]}"


def run_batch(flow, serials, *, workers=4, timeout=10, output="reports", connector=None):
    if workers < 1 or timeout <= 0:
        raise ValueError("并发数和等待时间必须大于零")
    serials = list(dict.fromkeys(serials))
    if not serials:
        raise ValueError("没有可执行的设备")
    if connector is None:
        import uiautomator2 as u2
        connector = u2.connect
    root = Path(output) / (datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid4().hex[:8])
    root.mkdir(parents=True, exist_ok=False)

    def execute(serial):
        folder = root / device_folder(serial)
        folder.mkdir()
        result = {"serial": serial, "status": "failed", "steps": [], "artifacts": str(folder)}
        phone = None
        started = time.monotonic()
        try:
            phone = Phone(connector(serial), serial, folder, timeout)
            flow(phone)
            result["status"] = "passed"
        except Exception as exc:
            result["error"] = f"{type(exc).__name__}: {exc}"
            (folder / "error.txt").write_text(traceback.format_exc(), encoding="utf-8")
            if phone:
                # 采集失败不能掩盖原始业务错误。
                for name, capture in (
                    ("screenshot", lambda: phone.screenshot("failure.png")),
                    ("hierarchy", lambda: (folder / "failure.xml").write_text(phone.raw.dump_hierarchy(), encoding="utf-8")),
                ):
                    try:
                        capture()
                    except Exception as capture_error:
                        result.setdefault("capture_errors", {})[name] = str(capture_error)
        finally:
            if phone:
                result["steps"] = phone.steps
            result["seconds"] = round(time.monotonic() - started, 3)
            (folder / "result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result

    with ThreadPoolExecutor(max_workers=min(workers, len(serials))) as pool:
        results = list(pool.map(execute, serials))
    report = {"created_at": datetime.now(timezone.utc).isoformat(), "results": results,
              "passed": sum(r["status"] == "passed" for r in results),
              "failed": sum(r["status"] == "failed" for r in results)}
    report_path = root / "summary.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report, report_path
