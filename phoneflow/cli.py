import argparse
from pathlib import Path
import sys

from .runner import load_flow, run_batch


def positive_int(value):
    result = int(value)
    if result < 1:
        raise argparse.ArgumentTypeError("必须是正整数")
    return result


def discover():
    from adbutils import adb
    return adb.list()


def select_devices(devices, requested):
    states = {item.serial: item.state for item in devices}
    if requested:
        invalid = [f"{s} ({states.get(s, '未连接')})" for s in requested if states.get(s) != "device"]
        if invalid:
            raise ValueError("指定设备不可用：" + ", ".join(invalid))
        return list(dict.fromkeys(requested))
    serials = [serial for serial, state in states.items() if state == "device"]
    if not serials:
        raise ValueError("没有已授权在线设备，请检查 adb devices")
    return serials


def main(argv=None):
    parser = argparse.ArgumentParser(description="PhoneFlow：写一个流程，批量运行手机")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("devices", help="列出 ADB 设备及授权状态")
    studio = sub.add_parser("studio", help="启动网页流程画布")
    studio.add_argument("--port", type=positive_int, default=8876)
    studio.add_argument("--data", default="studio_data", help="流程与任务保存目录")
    run = sub.add_parser("run", help="执行 Python 流程")
    run.add_argument("flow", type=Path)
    run.add_argument("--serial", action="append", help="指定设备，可重复；默认全部在线设备")
    run.add_argument("--workers", type=positive_int, default=4, help="并发设备数，默认 4")
    run.add_argument("--timeout", type=positive_int, default=10, help="控件等待秒数")
    run.add_argument("--output", default="reports")
    run.add_argument("--dry-run", action="store_true", help="只列出设备，不加载或运行流程")
    inspect = sub.add_parser("inspect", help="导出当前屏幕截图及控件 XML")
    inspect.add_argument("--serial", required=True)
    inspect.add_argument("--output", default="reports")
    args = parser.parse_args(argv)
    try:
        if args.command == "studio":
            from .web import serve
            serve(args.port, args.data)
            return 0
        devices = discover()
        if args.command == "devices":
            for device in devices:
                print(f"{device.serial}\t{device.state}")
            if not devices:
                print("没有检测到设备")
            return 0
        requested = [args.serial] if args.command == "inspect" else args.serial
        serials = select_devices(devices, requested)
        if args.command == "run":
            if not args.flow.is_file():
                raise ValueError(f"流程文件不存在：{args.flow}")
            print("目标设备：" + ", ".join(serials), flush=True)
            if args.dry_run:
                return 0
            flow = load_flow(args.flow)
        else:
            def flow(phone):
                phone.screenshot()
                (phone.output / "hierarchy.xml").write_text(phone.raw.dump_hierarchy(), encoding="utf-8")
        report, path = run_batch(flow, serials, workers=getattr(args, "workers", 1),
                                 timeout=getattr(args, "timeout", 10), output=args.output)
        for result in report["results"]:
            print(f"{result['serial']}: {result['status']}" + (f" — {result['error']}" if "error" in result else ""))
        print(f"成功 {report['passed']} / 失败 {report['failed']}，报告：{path.resolve()}")
        return 1 if report["failed"] else 0
    except Exception as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
