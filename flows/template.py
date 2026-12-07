"""复制此文件写自己的流程；所有动作放在 run 内。"""
from phoneflow import Phone


def run(phone: Phone):
    # phone.start("com.example.app")
    # phone.click(text="我的")
    # phone.click_if_exists(text="以后再说")
    # phone.input("你好", resourceId="com.example.app:id/input")
    # phone.wait(text="完成")
    # if phone.exists(text="下一页"):
    #     phone.click(text="下一页")
    # phone.swipe("up")
    # phone.click(xpath='//*[@text="确定"]')
    # phone.raw(...)  # 可直接使用原生 uiautomator2
    phone.screenshot()
