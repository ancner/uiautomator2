import json
import threading
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from phoneflow import Phone
from phoneflow.cli import main, select_devices
from phoneflow.runner import device_folder, load_flow, run_batch


def test_batch_isolates_failure_and_deduplicates(tmp_path):
    barrier = threading.Barrier(2)
    devices = {}

    def connect(serial):
        raw = Mock()
        raw.dump_hierarchy.return_value = "<hierarchy/>"
        devices[serial] = raw
        return raw

    def flow(phone):
        barrier.wait(timeout=5)
        with phone.step("业务操作"):
            if phone.serial == "bad":
                raise RuntimeError("original failure")
            phone.press("home")

    report, path = run_batch(flow, ["good", "bad", "good"], connector=connect, output=tmp_path)
    assert (report["passed"], report["failed"]) == (1, 1)
    assert json.loads(path.read_text(encoding="utf-8")) == report
    failed = report["results"][1]
    assert failed["steps"][0]["status"] == "failed"
    assert "original failure" in failed["error"]
    devices["bad"].screenshot.assert_called_once()
    devices["good"].press.assert_called_once_with("home")


def test_connection_and_capture_failures_preserve_reason(tmp_path):
    def connect(serial):
        if serial == "disconnected":
            raise ConnectionError("gone")
        raw = Mock()
        raw.screenshot.side_effect = RuntimeError("screen error")
        raw.dump_hierarchy.side_effect = RuntimeError("xml error")
        return raw

    def flow(phone):
        raise ValueError("business error")

    report, _ = run_batch(flow, ["disconnected", "online"], connector=connect, output=tmp_path)
    assert report["failed"] == 2
    assert "gone" in report["results"][0]["error"]
    assert "business error" in report["results"][1]["error"]
    assert len(report["results"][1]["capture_errors"]) == 2


def test_device_selection_rejects_unavailable():
    devices = [SimpleNamespace(serial="a", state="device"), SimpleNamespace(serial="b", state="unauthorized")]
    assert select_devices(devices, None) == ["a"]
    assert select_devices(devices, ["a", "a"]) == ["a"]
    with pytest.raises(ValueError, match="unauthorized"):
        select_devices(devices, ["a", "b"])
    with pytest.raises(ValueError):
        select_devices([], None)


def test_wait_timeout_and_optional_click(tmp_path):
    raw = Mock()
    raw.return_value.wait.return_value = False
    phone = Phone(raw, "a", tmp_path)
    assert not phone.click_if_exists(text="optional")
    raw.return_value.click.assert_not_called()
    with pytest.raises(TimeoutError):
        phone.input("secret", text="input")
    raw.return_value.set_text.assert_not_called()
    assert "secret" not in json.dumps(phone.steps)
    with pytest.raises(ValueError):
        phone.click()
    with pytest.raises(ValueError):
        phone.click(xpath="//*", text="invalid")


def test_retry_is_explicit_and_selective(tmp_path):
    phone = Phone(Mock(), "a", tmp_path)
    action = Mock(side_effect=[TimeoutError(), "ok"])
    assert phone.retry(action, delay=0) == "ok"
    assert action.call_count == 2
    other = Mock(side_effect=ValueError("no retry"))
    with pytest.raises(ValueError):
        phone.retry(other, delay=0)
    assert other.call_count == 1


def test_dry_run_does_not_import_flow(tmp_path, monkeypatch):
    path = tmp_path / "flow.py"
    path.write_text("raise RuntimeError('must not execute')", encoding="utf-8")
    monkeypatch.setattr("phoneflow.cli.discover", lambda: [SimpleNamespace(serial="a", state="device")])
    assert main(["run", str(path), "--dry-run"]) == 0


def test_loader_and_artifact_paths(tmp_path):
    assert device_folder("a:b") != device_folder("a_b")
    phone = Phone(Mock(), "a", tmp_path)
    for name in ["../oops.png", "..\\oops.png", "C:other.png"]:
        with pytest.raises(ValueError):
            phone.screenshot(name)
    path = tmp_path / "flow.py"
    path.write_text("def run(phone):\n    phone.press('home')\n", encoding="utf-8")
    flow = load_flow(path)
    flow(phone)
    phone.raw.press.assert_called_once_with("home")


def test_batch_cli_exit_codes(tmp_path, monkeypatch):
    monkeypatch.setattr("phoneflow.cli.discover", lambda: [SimpleNamespace(serial="a", state="device")])
    path = tmp_path / "flow.py"
    path.write_text("def run(phone): pass", encoding="utf-8")
    monkeypatch.setattr("phoneflow.cli.run_batch", lambda *a, **kw: (
        {"results": [], "passed": 0, "failed": 1}, tmp_path / "summary.json"))
    assert main(["run", str(path)]) == 1
    assert main(["run", str(path), "--serial", "missing"]) == 2


def test_xpath_exists_does_not_use_default_wait(tmp_path):
    raw = Mock()
    raw.xpath.return_value.exists = False
    phone = Phone(raw, "a", tmp_path)
    assert phone.exists(xpath="//*[@text='missing']") is False
    raw.xpath.return_value.wait.assert_not_called()


def test_start_failure_does_not_report_success(tmp_path):
    raw = Mock()
    raw.app_wait.return_value = 0
    phone = Phone(raw, "a", tmp_path, timeout=3)
    with pytest.raises(TimeoutError, match="com.missing"):
        phone.start("com.missing")
    assert phone.steps[0]["status"] == "failed"
    raw.app_wait.assert_called_once_with("com.missing", timeout=3, front=True)
