# -*- coding: utf-8 -*-
"""Appium 会话与设备的唯一入口（驱动层）。

职责边界：
    - 只负责「拿到一个可用的 driver」和「把设备/APK 准备好」，不写任何业务操作；
    - caps 只在这里写一份，Page Object 与用例都不关心启动细节。

两种设备模式（互斥，由 settings.Device.USE_APPIUM_AVD 决定）：
    A. AVD 模式：caps 里给 appium:avd=<AVD 名>，Appium 自己启动模拟器。
       ⚠️ appium:avd 要的是 **AVD 名称**（如 Lilishop_API30），填 emulator-5554 会报
       "avd not found"。
    B. UDID 模式：模拟器已启动（手点或 CI 自己拉起），caps 里给 appium:udid=<序列号>。
       切换方式：设置环境变量 LILISHOP_UDID=emulator-5554。

CLI（给 run_tests.ps1 / CI 复用，避免脚本里再抄一份 adb 命令）：
    python driver_util.py info          # 打印最终生效的 caps 与设备信息
    python driver_util.py ensure-device # 确保模拟器在线并 boot 完成（必要时拉起 AVD）
    python driver_util.py install-apk   # adb install -r 安装 APK（含失败兜底）
"""
from __future__ import annotations

import json
import subprocess
import sys
from typing import Dict, List, Optional

from appium import webdriver
from appium.options.android import UiAutomator2Options

from settings import Device


# --------------------------------------------------------------------------- adb 基座
def _adb(args: List[str], serial: Optional[str] = None, timeout: int = 60) -> str:
    """执行 adb 命令，返回 stdout+stderr 合并文本。

    统一在这里拼 -s：设备序列号来自配置，业务代码永远不用自己拼 adb 命令。
    """
    cmd = [Device.ADB]
    if serial:
        cmd += ["-s", serial]
    cmd += args
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             encoding="utf-8", errors="ignore")
    except FileNotFoundError as e:
        raise RuntimeError(f"找不到 adb：{Device.ADB}（检查 data/app.yaml 的 device.adb_path）") from e
    return (out.stdout or "") + (out.stderr or "")


def online_devices() -> List[str]:
    """解析 `adb devices`，只返回状态为 device（可用）的序列号"""
    serials = []
    for line in _adb(["devices"], timeout=20).splitlines():
        line = line.strip()
        if not line or line.startswith("List of devices") or line.startswith("*"):
            continue
        parts = line.split("\t")
        if len(parts) >= 2 and parts[1].strip() == "device":
            serials.append(parts[0].strip())
    return serials


def wait_for_boot(serial: str, timeout: int = 180) -> None:
    """等待模拟器进入可操作状态。

    这里**不用 Python 的 sleep 轮询**：改成 adb 客户端先 wait-for-device，
    再让设备端 shell 自己循环等 sys.boot_completed=1，主机侧只负责超时兜底。
    好处是没有固定 sleep、也不占 Python 主线程。
    """
    _adb(["wait-for-device"], serial=serial, timeout=timeout)
    _adb(["shell", 'while [ "$(getprop sys.boot_completed)" != "1" ]; do sleep 1; done'],
         serial=serial, timeout=timeout)


# --------------------------------------------------------------------------- 设备准备
def start_avd(avd_name: Optional[str] = None, wait: bool = True) -> str:
    """用 emulator.exe 拉起 AVD，返回设备序列号（通常是 emulator-5554）。

    说明：测试代码默认不需要调它——AVD 模式下 Appium 会自己拉起模拟器；
    这个函数是给 CI / run_tests.ps1 用的，因为 CI 需要先装 APK 再连 Appium。
    """
    avd = avd_name or Device.AVD_NAME
    if not avd:
        raise RuntimeError("未配置 AVD 名称（data/app.yaml: device.avd_name 或 LILISHOP_AVD）")

    # -no-snapshot-save：不污染快照；-no-boot-anim：缩短冷启动；-gpu swiftshader_indirect：
    # 机械盘/无独显机器上比 host GPU 更稳
    subprocess.Popen([Device.EMULATOR, "-avd", avd, "-no-snapshot-save",
                      "-no-boot-anim", "-gpu", "swiftshader_indirect"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not wait:
        return Device.UDID

    # wait-for-device 只保证「有设备上线」，先拿到序列号再等 boot 完成
    _adb(["wait-for-device"], timeout=Device.AVD_LAUNCH_TIMEOUT_MS // 1000)
    devices = online_devices()
    if not devices:
        raise RuntimeError(f"AVD {avd} 已拉起但 adb 看不到设备，检查 AVD 是否启动失败")
    serial = devices[0]
    wait_for_boot(serial, timeout=Device.AVD_READY_TIMEOUT_MS // 1000)
    return serial


def ensure_device(autostart: bool = True) -> str:
    """确保有一台可用设备，返回它的序列号。

    优先级：已在线设备 > 按配置拉起 AVD。两条都没有就直接报错，
    不静默跳过——设备都不在还跑 UI 用例，只会产出一堆误导性失败。
    """
    devices = online_devices()
    if devices:
        serial = Device.UDID if Device.UDID in devices else devices[0]
        wait_for_boot(serial, timeout=Device.AVD_READY_TIMEOUT_MS // 1000)
        return serial
    if not autostart:
        raise RuntimeError("没有在线设备，且 autostart=False")
    return start_avd(Device.AVD_NAME)


def is_app_installed(package: str = Device.APP_PACKAGE, serial: Optional[str] = None) -> bool:
    """判断包是否已安装（避免每次跑都重装）"""
    out = _adb(["shell", f"pm list packages {package}"], serial=serial, timeout=30)
    return package in out


def install_apk(apk: Optional[str] = None, serial: Optional[str] = None,
                reinstall: bool = True) -> str:
    """adb install 安装 APK，返回 adb 原始输出。

    常见失败的兜底（这两个坑几乎每个 Android 自动化都踩过）：
      1) INSTALL_FAILED_UPDATE_INCOMPATIBLE：设备上已有同包名不同签名的版本，
         先 adb uninstall <包名> 再装；
      2) INSTALL_FAILED_NO_MATCHING_ABIS：APK 的 ABI 与 AVD 镜像架构不一致，
         这个**不能靠重试解决**，必须换镜像（本 APK 含 x86，配 API30 x86 镜像）。
    """
    apk_path = apk or Device.APK
    serial = serial or Device.UDID
    args = ["install", "-r", "-g", apk_path] if reinstall else ["install", apk_path]
    out = _adb(args, serial=serial, timeout=180)

    if "INSTALL_FAILED_UPDATE_INCOMPATIBLE" in out:
        print(f"[APK] 签名/版本冲突，先卸载 {Device.APP_PACKAGE} 再安装")
        _adb(["uninstall", Device.APP_PACKAGE], serial=serial, timeout=60)
        out = _adb(["install", "-r", "-g", apk_path], serial=serial, timeout=180)

    if "INSTALL_FAILED_NO_MATCHING_ABIS" in out:
        raise RuntimeError(
            "APK 与模拟器 ABI 不匹配（INSTALL_FAILED_NO_MATCHING_ABIS）。\n"
            "  → 本 APK 含 arm64-v8a / armeabi-v7a / x86，请使用 x86 镜像的 AVD（如 API30 x86）。\n"
            "  → 64 位 only 的 API33 镜像装不上这个包。")

    if "Success" not in out:
        raise RuntimeError(f"APK 安装失败：\n{out}")
    return out


# --------------------------------------------------------------------------- caps / session
def build_options(no_reset: Optional[bool] = None) -> UiAutomator2Options:
    """构造 UiAutomator2 capabilities。

    关键项说明：
      - appium:noReset=True：不要清数据，保留登录态与已同意的隐私协议，
        整个测试周期只登录一次（对应验收标准 7）；
      - appium:chromedriverAutodownload=True：uni-app 页面在 WebView 里，
        需要与设备 WebView 版本匹配的 chromedriver，让 Appium 自动下载；
        服务端必须带 --allow-insecure "uiautomator2:chromedriver_autodownload"；
      - 不传 appium:app：APK 由 adb install 部署，session 只负责启动已安装的 App。
    """
    caps: Dict[str, object] = {
        "platformName": "Android",
        "appium:automationName": "UiAutomator2",
        "appium:appPackage": Device.APP_PACKAGE,
        "appium:appActivity": Device.APP_ACTIVITY,
        "appium:noReset": Device.NO_RESET if no_reset is None else no_reset,
        "appium:fullReset": False,
        "appium:autoGrantPermissions": True,
        "appium:chromedriverAutodownload": True,
        "appium:newCommandTimeout": 240,
        "appium:disableWindowAnimation": True,   # 关动画，减少「点到了但没响应」
        "appium:uiautomator2ServerInstallTimeout": 120000,
        "appium:adbExecTimeout": 60000,
        # 混合应用：uni-app 内容在 WebView 里，需要允许切上下文
        "appium:autoWebview": False,
    }

    if Device.USE_APPIUM_AVD:
        # AVD 模式：deviceName 填 AVD 名；不要同时给 udid，否则 Appium 会去连一个不存在的设备
        caps["appium:deviceName"] = Device.AVD_NAME
        caps["appium:avd"] = Device.AVD_NAME
        caps["appium:avdLaunchTimeout"] = Device.AVD_LAUNCH_TIMEOUT_MS
        caps["appium:avdReadyTimeout"] = Device.AVD_READY_TIMEOUT_MS
    else:
        # UDID 模式：连已启动模拟器
        caps["appium:deviceName"] = Device.UDID
        caps["appium:udid"] = Device.UDID

    return UiAutomator2Options().load_capabilities(caps)


def create_driver(no_reset: Optional[bool] = None) -> webdriver.Remote:
    """创建 Appium 会话（应由 conftest 的 session fixture 调用，全周期只建一次）"""
    options = build_options(no_reset=no_reset)
    driver = webdriver.Remote(Device.APPIUM_URL, options=options)
    # 隐式等待必须为 0：留着它会和显式等待叠加，把「元素不存在」变成隐性 sleep
    driver.implicitly_wait(Device.IMPLICIT_WAIT)
    return driver


def quit_driver(driver: Optional[webdriver.Remote]) -> None:
    """安全关闭会话（关闭失败不应影响用例结果）"""
    if driver is None:
        return
    try:
        driver.quit()
    except Exception:
        pass


# --------------------------------------------------------------------------- CLI
def _main(argv: List[str]) -> int:
    action = argv[1] if len(argv) > 1 else "info"

    if action == "info":
        print("=" * 60)
        print(f"Appium URL     : {Device.APPIUM_URL}")
        print(f"模式           : {'AVD 自动启动' if Device.USE_APPIUM_AVD else 'UDID 直连'}")
        print(f"AVD / UDID     : {Device.AVD_NAME or '-'} / {Device.UDID}")
        print(f"在线设备       : {online_devices() or '无'}")
        print(f"包名已安装     : {is_app_installed()}")
        print("caps:")
        print(json.dumps(build_options().to_capabilities(), ensure_ascii=False, indent=2))
        return 0

    if action == "ensure-device":
        serial = ensure_device()
        print(f"[设备] 就绪: {serial}")
        return 0

    if action == "install-apk":
        serial = ensure_device()
        print(install_apk(serial=serial).strip())
        print(f"[APK] 已安装到 {serial}: {Device.APP_PACKAGE}")
        return 0

    print(f"未知命令: {action}，可用: info | ensure-device | install-apk")
    return 2


if __name__ == "__main__":
    sys.exit(_main(sys.argv))
