# -*- coding: utf-8 -*-
"""adb 辅助能力：截图、网络开关、应用状态、性能数据采集。

为什么不用 driver 的能力：
    - WebView 上下文里 driver.get_screenshot_as_png() 在旧 chromedriver 上会超时；
    - 断网/飞行模式这类系统级操作，Appium 没有对应命令；
    - 前台 Activity 检查用 adb 比 driver.current_activity 更可靠（能识别系统弹窗）。

adb 路径与设备序列号全部来自 settings（data/app.yaml），本文件不允许硬编码。
"""
import subprocess
from pathlib import Path
from typing import List

from settings import Device, SCREENSHOT_DIR


def _run(args: List[str], timeout: int = 30) -> str:
    """执行 adb -s <UDID> <args>，返回 stdout+stderr"""
    cmd = [Device.ADB, "-s", Device.UDID] + args
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             encoding="utf-8", errors="ignore")
    except FileNotFoundError as e:
        raise RuntimeError(f"找不到 adb：{Device.ADB}（检查 data/app.yaml: device.adb_path）") from e
    return (out.stdout or "") + (out.stderr or "")


def shell(cmd: str, timeout: int = 30) -> str:
    return _run(["shell", cmd], timeout=timeout)


def screenshot(name: str) -> Path:
    """整屏截图到 screenshots/<name>.png（比 Appium 截图稳，WebView 内也不会超时）"""
    remote = f"/sdcard/{name}.png"
    local = SCREENSHOT_DIR / f"{name}.png"
    shell(f"screencap -p {remote}")
    _run(["pull", remote, str(local)])
    shell(f"rm -f {remote}")
    return local


def wake_up() -> None:
    """点亮屏幕：模拟器休眠后所有点击都会「点空气」"""
    shell("input keyevent KEYCODE_WAKEUP")


def unlock() -> None:
    """解锁（模拟器默认无锁屏，这里兜底，防止锁屏导致点击无效）"""
    shell("input keyevent 82")


def wifi(enable: bool) -> None:
    """断网/恢复，用于异常场景。API30 上 svc wifi 可用"""
    shell(f"svc wifi {'enable' if enable else 'disable'}")


def airplane(enable: bool) -> None:
    shell(f"cmd connectivity airplane-mode {'enable' if enable else 'disable'}")


def app_stop(package: str = Device.APP_PACKAGE) -> None:
    shell(f"am force-stop {package}")


def app_start(package: str = Device.APP_PACKAGE, activity: str = Device.APP_ACTIVITY) -> None:
    shell(f"am start -n {package}/{activity}")


def current_focus() -> str:
    """当前焦点窗口（形如 mCurrentFocus=Window{... <包名>/<Activity>}）"""
    return shell("dumpsys window | grep -i mCurrentFocus").strip()


def webview_devtools_pid() -> str:
    """App 进程的 webview devtools socket 名，空表示 WebView 调试未开启"""
    out = shell("cat /proc/net/unix | grep -o 'webview_devtools_remote_[0-9]*'")
    return out.strip().splitlines()[0] if out.strip() else ""


def gfxinfo(package: str = Device.APP_PACKAGE) -> str:
    """帧率原始数据，配合性能基线用例使用"""
    return shell(f"dumpsys gfxinfo {package}", timeout=60)
