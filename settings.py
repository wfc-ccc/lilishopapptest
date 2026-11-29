# -*- coding: utf-8 -*-
"""全局配置（项目唯一配置入口）。

取值优先级（高 → 低）：
    1. 环境变量（CI / 本地临时切换用，命名见每个字段的注释）
    2. data/*.yaml（日常维护用，改配置不用改代码）
    3. 本文件里的默认值（兜底，保证任何情况下都能 import 成功）

约定：
    - 用例与 Page Object **不允许**出现 AVD 名、UDID、包名、Activity、Appium 地址、
      账号、商品 ID 的硬编码，一律从这里或 data/*.yaml 取；
    - 新增配置项时先加进 data/app.yaml，再在这里做「yaml + 环境变量」映射，
      不要直接在业务代码里 os.getenv；
    - 全项目统一 `from settings import Device, Account, Trade, Env, Search`。
      历史上的 config.py 兼容门面已并入本文件，项目内不再有第二个配置入口
      （否则改一处漏一处，CI 上最难查的就是"本地生效、流水线不生效"）。
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Dict, Iterable, Optional

import yaml

# --------------------------------------------------------------------------- 目录
BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"                        # 运行日志 + 失败时的 page_source 快照
REPORT_DIR = BASE_DIR / "reports"                  # pytest-html / allure 报告
SCREENSHOT_DIR = BASE_DIR / "screenshots"          # 失败截图（仅失败时写入，全绿为空属正常）
ALLURE_DIR = REPORT_DIR / "allure-results"         # allure 原始结果
DATA_DIR = BASE_DIR / "data"                       # 配置与数据驱动参数（*.yaml / *.json）


def _ensure_dirs() -> None:
    """启动时确保输出目录存在（报告/截图/日志目录缺失会让首个用例直接报错）"""
    for d in (LOG_DIR, REPORT_DIR, SCREENSHOT_DIR, ALLURE_DIR, DATA_DIR):
        d.mkdir(parents=True, exist_ok=True)


_ensure_dirs()


# --------------------------------------------------------------------------- 工具
def md5(text: str) -> str:
    """接口层签名用的 md5（32 位小写）"""
    return hashlib.md5(text.encode("utf-8")).hexdigest()


def load_yaml(name: str) -> Dict[str, Any]:
    """读取 data/<name>.yaml。

    - 文件不存在时返回空字典而不是抛错：配置应允许缺省，
      缺省时靠代码默认值兜底，不能因为少一个 yaml 就跑不起来；
    - 顶层必须是映射（dict），避免把配置写成数组导致后面 `.get()` 全崩。
    """
    path = DATA_DIR / (name if name.endswith((".yaml", ".yml")) else f"{name}.yaml")
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{path.name} 顶层必须是键值映射，实际是 {type(raw).__name__}")
    return raw


def _first_env(keys: Iterable[str]) -> Optional[str]:
    """按顺序返回第一个非空环境变量值（用于兼容历史变量名）"""
    for key in keys:
        value = os.getenv(key)
        if value is not None and value.strip() != "":
            return value.strip()
    return None


def _val(env_keys: Iterable[str], yaml_value: Any, default: Any) -> Any:
    """环境变量 > yaml > 默认值，并保持 yaml 里的类型（int/bool/str）"""
    env = _first_env(env_keys)
    if env is not None:
        if isinstance(default, bool):
            return env.lower() in ("1", "true", "yes", "on")
        if isinstance(default, int) and not isinstance(default, bool):
            return int(env)
        return env
    if yaml_value is not None:
        return yaml_value
    return default


def _as_bool(value: Any, default: bool = False) -> bool:
    """把 yaml 里可能写成 'true'/1/'on' 的值统一成 bool"""
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on")
    return default


# --------------------------------------------------------------------------- 配置源
_APP_CFG: Dict[str, Any] = load_yaml("app")
_DEV_CFG: Dict[str, Any] = _APP_CFG.get("device") or {}
_ACC_CFG: Dict[str, Any] = _APP_CFG.get("account") or {}
_TRADE_CFG: Dict[str, Any] = _APP_CFG.get("trade") or {}
_TIME_CFG: Dict[str, Any] = _APP_CFG.get("timeout") or {}


# --------------------------------------------------------------------------- 服务地址
class Env:
    """被测服务地址（与前端 config/api.js 保持一致：buyer 域名 + /buyer 前缀）。

    注：本任务是 App 端测试，这里只为保留接口层用例的可用性，UI 用例不依赖它。
    """

    BUYER_HOST = _val(("LILISHOP_BUYER_HOST",), None, "https://buyer-api.pickmall.cn")
    BUYER_API = f"{BUYER_HOST}/buyer"
    H5_SITE = _val(("LILISHOP_H5",), None, "https://m-b2b2c.pickmall.cn")
    API_TIMEOUT = _val(("LILISHOP_API_TIMEOUT",), None, 10)


# --------------------------------------------------------------------------- 设备
class Device:
    """Android Studio AVD 模拟器参数。

    两种连接模式（互斥，由「是否显式设置了 UDID 环境变量」决定）：
      A. AVD 模式（默认）：把 appium:avd 交给 Appium，由 Appium 自己启动模拟器；
         deviceName 填 AVD 名，**不能**填 emulator-5554。
      B. UDID 模式：模拟器已经手动/CI 启动好了，用 appium:udid 挂上去。
         切到该模式：set LILISHOP_UDID=emulator-5554（或历史变量 ANDROID_UDID）。
    """

    APPIUM_URL = _val(("LILISHOP_APPIUM_URL", "APPIUM_URL"), _DEV_CFG.get("appium_url"),
                      "http://127.0.0.1:4723")

    # AVD 名称（Android Studio Device Manager 里显示的那个名字）
    AVD_NAME = _val(("LILISHOP_AVD", "ANDROID_AVD"), _DEV_CFG.get("avd_name"), "")

    # 显式 UDID：只有在环境变量里给了值才算「显式」，yaml 里的 udid 仅作展示/CLI 提示
    UDID_ENV = _first_env(("LILISHOP_UDID", "ANDROID_UDID"))
    UDID = UDID_ENV or str(_DEV_CFG.get("udid") or "") or "emulator-5554"
    USE_APPIUM_AVD = UDID_ENV is None and bool(AVD_NAME)

    # APK 与包信息（包名/Activity 已用 aapt2 dump badging 核对：v4.5.4）
    APK = _val(("LILISHOP_APK",), _DEV_CFG.get("apk_path"),
               r"D:\Android\apk\lilishop\lilishop.apk")
    APP_PACKAGE = _val(("LILISHOP_APP_PACKAGE",), _DEV_CFG.get("app_package"), "cn.lili.lilishop")
    APP_ACTIVITY = _val(("LILISHOP_APP_ACTIVITY",), _DEV_CFG.get("app_activity"),
                        "io.dcloud.PandoraEntry")

    # 工具链路径（adb/emulator 也要外置，换机器只改 yaml）
    ADB = _val(("LILISHOP_ADB",), _DEV_CFG.get("adb_path"),
               r"D:\Android\Sdk\platform-tools\adb.exe")
    EMULATOR = _val(("LILISHOP_EMULATOR",), _DEV_CFG.get("emulator_path"),
                    r"D:\Android\Sdk\emulator\emulator.exe")

    # 会话行为：no_reset=True 保留登录态与已同意的隐私协议
    NO_RESET = _as_bool(_val(("LILISHOP_NO_RESET",), _DEV_CFG.get("no_reset"), True), True)
    AVD_LAUNCH_TIMEOUT_MS = int(_DEV_CFG.get("avd_launch_timeout_ms") or 120000)
    AVD_READY_TIMEOUT_MS = int(_DEV_CFG.get("avd_ready_timeout_ms") or 120000)

    # 等待策略：隐式等待必须为 0，否则「找不到元素」会变成隐性 sleep
    IMPLICIT_WAIT = 0
    PAGE_TIMEOUT = int(_val(("LILISHOP_PAGE_TIMEOUT",), _TIME_CFG.get("page"), 25))
    ELEMENT_TIMEOUT = int(_val(("LILISHOP_ELEMENT_TIMEOUT",), _TIME_CFG.get("element"), 15))

    # App 内固定资源（实测确认）：
    #   底部 tab：cn.lili.lilishop:id/tabTV（text 为 首页/分类/购物车/我的）
    #   隐私弹窗确认按钮：cn.lili.lilishop:id/btn_custom_privacy_sure
    WEBVIEW = f"WEBVIEW_{APP_PACKAGE}"
    NATIVE = "NATIVE_APP"
    TAB_ID = f"{APP_PACKAGE}:id/tabTV"
    PRIVACY_BTN_ID = f"{APP_PACKAGE}:id/btn_custom_privacy_sure"


# --------------------------------------------------------------------------- 账号
class Account:
    """演示站测试账号（测试环境短信验证码固定 111111）"""

    MOBILE = _val(("LILISHOP_MOBILE",), _ACC_CFG.get("mobile"), "13011111111")
    SMS_CODE = _val(("LILISHOP_SMS_CODE",), _ACC_CFG.get("sms_code"), "111111")
    PASSWORD = _val(("LILISHOP_PASSWORD",), _ACC_CFG.get("password"), "123456")
    PASSWORD_MD5 = md5(PASSWORD)

    # 接口层登录态（未注入时相关用例自动 skip，与 App 端登录互不影响）
    TOKEN = (_val(("LILISHOP_TOKEN",), None, "") or "").strip()
    REFRESH_TOKEN = (_val(("LILISHOP_REFRESH_TOKEN",), None, "") or "").strip()


# --------------------------------------------------------------------------- 搜索
class Search:
    """搜索相关参数（接口层与 UI 层共用）"""

    KEYWORD = _val(("LILISHOP_KEYWORD",), None, "手机")
    PAGE_SIZE = 10


# --------------------------------------------------------------------------- 交易
class Trade:
    """交易链路参数：入口、商品、收货信息、是否真的提交订单。

    entry 默认 category：
      - 已知缺陷 BUG-006：App 搜索结果页列表空白（详见 缺陷清单.md），
        「搜索 → 详情」链在 App 端实际走不通，所以默认从分类页逐级进商品；
      - 缺陷修复后想走搜索入口：set LILISHOP_TRADE_ENTRY=search，用例无需改动。
    """

    ENTRY = _val(("LILISHOP_TRADE_ENTRY",), _TRADE_CFG.get("entry"), "category")
    KEYWORD = _val(("LILISHOP_TRADE_KEYWORD",), _TRADE_CFG.get("keyword"), "手机")
    GOODS_ID = _val(("LILISHOP_GOODS_ID",), _TRADE_CFG.get("goods_id"), "")
    SKU_INDEX = int(_val(("LILISHOP_SKU_INDEX",), _TRADE_CFG.get("sku_index"), 0))

    # 收货信息：没有默认地址时，订单确认页会要求先新增地址，用例会明确失败提示
    RECEIVER: Dict[str, str] = _TRADE_CFG.get("receiver") or {
        "name": "自动化测试",
        "mobile": "13011111111",
        "region": "北京市 北京市 朝阳区",
        "detail": "自动化测试地址 1 号",
    }

    # 是否真的点「提交订单」：会产生一条真实订单记录，默认关闭以外的环境用环境变量打开
    ALLOW_SUBMIT = _as_bool(_val(("LILISHOP_ALLOW_SUBMIT",), _TRADE_CFG.get("allow_submit"), True), True)


if __name__ == "__main__":
    # 便于排查：python settings.py 直接打印最终生效的配置
    print("=" * 60)
    print(f"配置目录      : {BASE_DIR}")
    print(f"Appium        : {Device.APPIUM_URL}")
    print(f"设备模式      : {'AVD 自动启动' if Device.USE_APPIUM_AVD else 'UDID 连接'}")
    print(f"AVD / UDID    : {Device.AVD_NAME or '-'} / {Device.UDID}")
    print(f"APK           : {Device.APK}")
    print(f"包名 / Activity: {Device.APP_PACKAGE} / {Device.APP_ACTIVITY}")
    print(f"账号 / 验证码  : {Account.MOBILE} / {Account.SMS_CODE}")
    print(f"交易入口      : {Trade.ENTRY}（关键词 {Trade.KEYWORD}）")
    print("=" * 60)
