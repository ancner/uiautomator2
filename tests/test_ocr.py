import threading
from unittest.mock import Mock

import pytest

from phoneflow.graph import Cancelled
from phoneflow.ocr import execute_ocr, find_text
from phoneflow.phone import Phone


def recognized():
    return {"text": "确 定 HELLO 确 定", "lines": [{"text": "确 定 HELLO 确 定", "words": [
        {"text": "确", "bounds": [10, 20, 30, 40]},
        {"text": "定", "bounds": [30, 20, 50, 40]},
        {"text": "HELLO", "bounds": [60, 20, 110, 40]},
        {"text": "确", "bounds": [120, 20, 140, 40]},
        {"text": "定", "bounds": [140, 20, 160, 40]},
    ]}]}


def test_ocr_matches_characters_duplicates_and_case():
    matches = find_text(recognized(), "确定")
    assert len(matches) == 2
    assert matches[0]["bounds"] == [10, 20, 50, 40]
    assert matches[1]["x"] == 140
    assert find_text(recognized(), "hello")[0]["x"] == 85
    assert not find_text(recognized(), "确定", "equals")
    assert find_text(recognized(), "确定hello确定", "equals")
    with pytest.raises(ValueError): find_text(recognized(), "  ")


@pytest.mark.parametrize("kind", ["ocr_read", "ocr_find", "ocr_click", "ocr_branch"])
def test_ocr_adapters(kind, tmp_path, monkeypatch):
    engine = Mock(return_value=recognized())
    monkeypatch.setattr("phoneflow.ocr.recognize", engine)
    raw = Mock()
    p = dict(language="auto", timeout=2, text="确定", match="contains", index=1)
    result = execute_ocr(kind, p, Phone(raw, "phone", tmp_path), threading.Event(), Cancelled)
    if kind == "ocr_click": raw.click.assert_called_once_with(140, 30)
    else: raw.click.assert_not_called()
    if kind == "ocr_branch": assert result is True
    if kind == "ocr_read": assert result["text"] == recognized()["text"]


def test_ocr_missing_branch_and_failures(tmp_path, monkeypatch):
    monkeypatch.setattr("phoneflow.ocr.recognize", lambda *a: {"text": "", "lines": []})
    phone = Phone(Mock(), "phone", tmp_path)
    params = dict(language="auto", timeout=.01, text="missing", match="contains", index=0)
    assert execute_ocr("ocr_branch", params, phone, threading.Event(), Cancelled) is False
    with pytest.raises(TimeoutError): execute_ocr("ocr_click", params, phone, threading.Event(), Cancelled)
    phone.raw.click.assert_not_called()
    monkeypatch.setattr("phoneflow.ocr.recognize", Mock(side_effect=RuntimeError("language missing")))
    with pytest.raises(RuntimeError): execute_ocr("ocr_branch", params, phone, threading.Event(), Cancelled)


def test_ocr_does_not_click_after_stop(tmp_path, monkeypatch):
    stop = threading.Event()
    def recognize(*a):
        stop.set()
        return recognized()
    monkeypatch.setattr("phoneflow.ocr.recognize", recognize)
    phone = Phone(Mock(), "phone", tmp_path)
    with pytest.raises(Cancelled):
        execute_ocr("ocr_click", dict(language="auto", timeout=2, text="确定", match="contains"), phone, stop, Cancelled)
    phone.raw.click.assert_not_called()
