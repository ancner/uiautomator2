import copy
import json
import threading
from unittest.mock import Mock

from PIL import Image, ImageDraw
import pytest

from phoneflow.catalog import CATALOG
from phoneflow.graph import Cancelled, execute_graph, validate_graph
from phoneflow.phone import Phone
from phoneflow.templates import TemplateStore, encode_image
from phoneflow.vision import execute_visual, match_image
from phoneflow.web import Studio


def picture():
    icon = Image.new("RGBA", (42, 36), "#eef1f3")
    draw = ImageDraw.Draw(icon)
    draw.rectangle((4, 5, 28, 30), fill="#137e60")
    draw.ellipse((15, 9, 35, 25), fill="#ffad21")
    draw.line((8, 9, 23, 26), fill="white", width=3)
    screen = Image.new("RGB", (360, 260), "#eef1f3")
    screen.paste(icon, (30, 50));screen.paste(icon, (230, 180))
    return screen, icon


def parameters(kind="image_find", **changes):
    return {**{f["key"]: copy.deepcopy(f["default"]) for f in CATALOG[kind]["fields"]}, **changes}


def stored(tmp_path, icon, reference=None):
    store = TemplateStore(tmp_path / "templates")
    asset = store.save(dict(name="测试图标", image=encode_image(icon), reference=reference or []))
    return store, asset


def test_exact_multiple_matches_and_no_match(tmp_path):
    screen, icon = picture()
    _, asset = stored(tmp_path, icon)
    result = match_image(screen, asset, parameters())
    assert result["count"] == 2
    assert result["matches"][0]["bounds"] == [30, 50, 72, 86]
    assert result["matches"][1]["bounds"] == [230, 180, 272, 216]
    assert result["best_score"] > .999
    assert not match_image(Image.new("RGB", screen.size, "#eef1f3"), asset, parameters())["found"]


def test_roi_and_reference_resolution(tmp_path):
    screen, icon = picture()
    _, asset = stored(tmp_path, icon, [360, 260])
    assert match_image(screen, asset, parameters(left=.5,top=.5))["count"] == 1
    resized = screen.resize((720, 520), Image.Resampling.LANCZOS)
    result = match_image(resized, asset, parameters(scale_min=1,scale_max=1,scale_steps=1))
    assert result["count"] == 2
    assert abs(result["matches"][0]["x"] - 102) <= 1
    assert result["matches"][0]["scale"] == 2


def test_multiscale_and_transparency(tmp_path):
    _, icon = picture()
    transparent = icon.copy()
    for x in range(transparent.width):
        for y in range(transparent.height):
            if transparent.getpixel((x,y))[:3] == (238,241,243): transparent.putpixel((x,y),(0,0,0,0))
    screen = Image.new("RGB", (200,150), "#20416a")
    scaled = transparent.resize((63,54), Image.Resampling.LANCZOS)
    screen.paste(scaled,(70,60),scaled)
    _, asset = stored(tmp_path,transparent)
    result = match_image(screen, asset, parameters(scale_min=1.5,scale_max=1.5,scale_steps=1,threshold=.85))
    assert result["count"] == 1
    assert result["matches"][0]["bounds"] == [70,60,133,114]


def test_color_vs_gray_and_uniform_template(tmp_path):
    screen, icon = picture()
    _, asset = stored(tmp_path,icon)
    grayscale = screen.convert("L").convert("RGB")
    assert match_image(grayscale,asset,parameters(color_mode="gray"))["count"] == 2
    assert not match_image(grayscale,asset,parameters(threshold=.97))["found"]
    _, flat = stored(tmp_path,Image.new("RGB",(8,8),"black"))
    assert not match_image(Image.new("RGB",(30,30),"white"),flat,parameters())["found"]


@pytest.mark.parametrize("kind",["image_find","image_wait","image_click","image_branch","image_wait_gone"])
def test_visual_actions_and_stop(tmp_path,kind):
    screen, icon=picture();store,asset=stored(tmp_path,icon)
    raw=Mock();raw.screenshot.return_value=Image.new("RGB",screen.size,"white") if kind=="image_wait_gone" else screen
    phone=Phone(raw,"phone",tmp_path/"out");phone.template_store=store
    result=execute_visual(kind,parameters(kind,template=asset["id"]),phone,threading.Event(),Cancelled)
    if kind=="image_click": raw.click.assert_called_once_with(51,68)
    else: raw.click.assert_not_called()
    if kind=="image_branch": assert result is True
    assert (phone.output/"image-match.png").exists()
    stop=threading.Event();stop.set()
    with pytest.raises(Cancelled): execute_visual(kind,parameters(kind,template=asset["id"]),phone,stop,Cancelled)


def test_missing_and_outside_offset_do_not_click(tmp_path):
    screen,icon=picture();store,asset=stored(tmp_path,icon)
    raw=Mock();raw.screenshot.return_value=Image.new("RGB",screen.size,"white")
    phone=Phone(raw,"phone",tmp_path/"out");phone.template_store=store
    p=parameters("image_click",template=asset["id"],timeout=0)
    with pytest.raises(TimeoutError): execute_visual("image_click",p,phone,threading.Event(),Cancelled)
    assert execute_visual("image_branch",p,phone,threading.Event(),Cancelled) is False
    raw.screenshot.return_value=screen;p["offset_x"]=8192
    with pytest.raises(ValueError,match="超出屏幕"): execute_visual("image_click",p,phone,threading.Event(),Cancelled)
    raw.click.assert_not_called()


def test_duplicate_index_double_and_long_click(tmp_path):
    screen,icon=picture();store,asset=stored(tmp_path,icon)
    raw=Mock();raw.screenshot.return_value=screen
    phone=Phone(raw,"phone",tmp_path/"out");phone.template_store=store
    p=parameters("image_click",template=asset["id"],index=1,offset_x=3,action="double")
    execute_visual("image_click",p,phone,threading.Event(),Cancelled)
    raw.double_click.assert_called_once_with(254,198)
    p["action"]="long"
    execute_visual("image_click",p,phone,threading.Event(),Cancelled)
    raw.long_click.assert_called_once_with(254,198,duration=.5)


def test_cancellation_after_capture_prevents_click(tmp_path):
    screen,icon=picture();store,asset=stored(tmp_path,icon)
    stop=threading.Event()
    def capture():
        stop.set()
        return screen
    raw=Mock();raw.screenshot.side_effect=capture
    phone=Phone(raw,"phone",tmp_path/"out");phone.template_store=store
    with pytest.raises(Cancelled):execute_visual("image_click",parameters("image_click",template=asset["id"]),phone,stop,Cancelled)
    raw.click.assert_not_called()


def test_assets_roundtrip_validation_and_immutability(tmp_path):
    _,icon=picture();store,asset=stored(tmp_path,icon)
    imported=TemplateStore(tmp_path/"imported")
    imported.import_bundle({asset["id"]:asset})
    assert imported.get(asset["id"])==asset
    with pytest.raises(ValueError): store.get("../outside")
    with pytest.raises(ValueError): store.save(dict(name="empty",image=encode_image(Image.new("RGBA",(10,10),(0,0,0,0)))))
    wrong=dict(asset,image=encode_image(Image.new("RGB",(10,10),"red")))
    with pytest.raises(ValueError,match="ID 不符"): imported.import_bundle({asset["id"]:wrong})
    assert imported.get(asset["id"])==asset


def test_preview_and_graph_run_use_same_matching(tmp_path):
    screen,icon=picture();studio=Studio(tmp_path/"studio")
    asset=studio.templates.save(dict(name="target",image=encode_image(icon)))
    params=parameters("image_click",template=asset["id"])
    preview=studio.visual_test(dict(image=encode_image(screen),params=params))
    assert preview["count"]==2 and preview["image"].startswith("data:image/png;base64,")
    graph=dict(version=1,name="test",nodes=[dict(id="s",type="start"),dict(id="m",type="image_click",params=params),dict(id="e",type="end")],
               edges=[dict(source="s",target="m",port="next"),dict(source="m",target="e",port="next")])
    raw=Mock();raw.screenshot.return_value=screen
    phone=Phone(raw,"p",tmp_path/"out");phone.template_store=studio.templates
    result=execute_graph(graph,phone,threading.Event(),lambda e:None)
    assert result["result"]["x"]==preview["matches"][0]["x"]
    params["left"]=.9;params["right"]=.1
    with pytest.raises(ValueError,match="搜索区域"):validate_graph(graph)
