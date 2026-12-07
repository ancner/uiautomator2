"""示例会打开系统设置并截图。"""
from phoneflow import Phone


def run(phone: Phone):
    with phone.step("打开系统设置并截图"):
        phone.start("com.android.settings")
        phone.screenshot("settings.png")
    phone.press("home")
