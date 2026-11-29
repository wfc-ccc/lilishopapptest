# -*- coding: utf-8 -*-
"""pytest 公共装置（UI 主、接口层兼容）。

fixture 分层：
    driver      session   —— 整个测试周期只初始化一次 Appium 会话（App 冷启动 15s，逐条重启纯浪费）
    app         session   —— BasePage 实例，负责上下文/原生/WebView 公共能力
    home        function  —— 每条 UI 用例从「首页 tab」出发，保证起点一致
    logged_in   session   —— 需要登录态的用例共用一次登录结果（no_reset 保证后续复用）
    api/api_authed        —— 接口层遗留 fixture，UI 用例不依赖

失败取证（验收标准 8）：
    截图（adb screencap）+ page_source + 上下文快照，同时进 Allure 附件和 pytest-html extras。
    只把文件路径写进 report.sections 是不够的：CI 归档时路径会失效，报告里看不到证据。

顺序无关（验收标准 9）：
    旧版靠 pytest_collection_modifyitems 强制按文件名排序来规避 WebView 槽位抢占，
    本质是「用例互相污染」。现在改成 autouse 的 reset_ui_state：
    每条 ui 用例开始前把 App 复位到首页 tab，页面被抢占就重启 App 恢复。
"""
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from api.lilishop_client import LilishopClient  # noqa: E402
from settings import Account, Device, Env, LOG_DIR, SCREENSHOT_DIR  # noqa: E402
from pages.base_page import BasePage  # noqa: E402
from pages.home_page import HomePage  # noqa: E402
from utils.logger import log  # noqa: E402


# --------------------------------------------------------------------------- 接口层（遗留）
@pytest.fixture(scope="session")
def api() -> LilishopClient:
    """匿名客户端（公开接口）"""
    client = LilishopClient()
    log.info(f"匿名客户端就绪，uuid={client.uuid}")
    return client


@pytest.fixture(scope="session")
def api_authed() -> LilishopClient:
    """带 token 的客户端；未注入 LILISHOP_TOKEN 时相关用例自动 skip"""
    if not Account.TOKEN:
        pytest.skip("未提供 LILISHOP_TOKEN，跳过需要登录态的接口用例（见 README「登录态获取」）")
    return LilishopClient(token=Account.TOKEN)


# --------------------------------------------------------------------------- 驱动
@pytest.fixture(scope="session")
def driver():
    """session 级 Appium 会话：全周期只建一次，no_reset=True 保留登录态"""
    import driver_util

    d = driver_util.create_driver()
    log.info(f"Appium 会话已创建: {d.session_id}")
    log.info(f"设备模式: {'AVD 自动启动' if Device.USE_APPIUM_AVD else 'UDID 直连'} "
             f"({Device.AVD_NAME or Device.UDID})")
    yield d
    driver_util.quit_driver(d)
    log.info("Appium 会话已关闭")


@pytest.fixture(scope="session")
def app(driver) -> BasePage:
    """页面对象基类实例（session 级，页面对象无状态，可安全共享）"""
    page = BasePage(driver)
    page.to_native()
    page.dismiss_privacy()
    page.poll_bool(lambda: bool(page.tab_elements()), timeout=30, interval=1)
    return page


@pytest.fixture(scope="session")
def logged_in(app) -> BasePage:
    """已登录态（session 级只登录一次）。

    已登录时直接返回，不重复走短信流程；未登录则按 data/app.yaml 的账号登录。

    失败策略说明：
        产品/脚本原因导致的登录失败应当**红灯**，这里之所以把 LoginError 转成 skip，
        是因为演示环境启用了滑动拼图人机校验（自动化无法通过，且这不属于被测缺陷）。
        skip 信息里写清处理办法，报告里一眼能看到是环境阻断而不是用例写错。
        如果团队要求「登录不通就红」，把下面 pytest.skip 换成 raise 即可。
    """
    from pages.login_page import LoginError, LoginPage

    page = LoginPage(app.driver)
    if page.is_logged_in():
        log.info("已是登录态，复用现有会话")
        return app
    try:
        page.login(Account.MOBILE, Account.SMS_CODE)
    except LoginError as e:
        pytest.skip(f"[环境阻断] App 登录无法自动化：{e}")
    return app


# --------------------------------------------------------------------------- 页面
@pytest.fixture()
def home(app) -> HomePage:
    """每条 UI 用例的统一起点：首页 tab 且内容已渲染"""
    page = HomePage(app.driver)
    page.open()
    return page


# --------------------------------------------------------------------------- 状态复位
@pytest.fixture(autouse=True)
def reset_ui_state(request):
    """UI 用例前置复位（autouse，仅对带 ui marker 的用例生效）。

    为什么不用 fixture 内断言：
        前置失败应该在 setup 阶段报 error，且信息要指向「App 状态」而不是业务断言。
        这里只保证「回到首页」，页面是否真的加载完成由用例自己断言（职责分离）。
    """
    if request.node.get_closest_marker("ui") is None:
        return
    app = request.getfixturevalue("app")
    page = HomePage(app.driver)
    page.open()


# --------------------------------------------------------------------------- 失败取证
def _attach_allure(path: Path, name: str, mime: str) -> None:
    """把证据文件塞进 Allure 附件（allure 未安装时静默跳过）"""
    try:
        import allure
    except ImportError:
        return
    try:
        allure.attach.file(str(path), name=name, attachment_type=mime)
    except Exception as e:  # 附件失败不能掩盖原始断言错误
        log.warning(f"Allure 附件失败: {e}")


def _attach_html(report, label: str, path_or_text: str, is_image: bool = False) -> None:
    """把证据塞进 pytest-html 的 extras（pytest-html 未安装时静默跳过）"""
    try:
        from pytest_html import extras
    except ImportError:
        return
    try:
        item = extras.image(path_or_text) if is_image else extras.text(path_or_text, label)
        report.extras = list(getattr(report, "extras", []) or []) + [item]
    except Exception as e:
        log.warning(f"pytest-html extras 写入失败: {e}")


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """失败时自动截图 + dump page source（仅 call 阶段真正 failed 才取证）

    注意判据用 report.failed 而不是 `not report.passed`：
        skipped（含环境阻断 skip、xfail）不是失败，不该产出 FAIL_*.png，
        否则 screenshots/ 里会混进一堆「跳过也截图」的噪音，看报告的人会误判。
    """
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed:
        return

    driver = item.funcargs.get("driver")
    if driver is None:
        base = item.funcargs.get("app") or item.funcargs.get("home")
        driver = getattr(base, "driver", None)
    if driver is None:
        return

    name = item.nodeid.replace("\\", "_").replace("/", "_").replace("::", "_").replace(".py", "")
    name = "".join(ch for ch in name if ch.isalnum() or ch in "_-")[:80]

    # 1) 截图：优先 adb（WebView 上下文内 Appium 截图会超时），失败再退回 driver
    shot_path = None
    try:
        from utils import adb_helper
        adb_helper.wake_up()
        shot_path = adb_helper.screenshot(f"FAIL_{name}")
        log.error(f"用例失败，已截图: {shot_path}")
    except Exception as e:
        log.warning(f"adb 截图失败，改用 driver 截图: {e}")
        try:
            shot_path = SCREENSHOT_DIR / f"FAIL_{name}.png"
            driver.save_screenshot(str(shot_path))
        except Exception as e2:
            log.warning(f"driver 截图也失败: {e2}")
            shot_path = None

    if shot_path is not None and Path(shot_path).exists():
        report.sections.append(("screenshot", str(shot_path)))
        _attach_allure(Path(shot_path), f"失败截图 {name}", "image/png")
        _attach_html(report, "失败截图", str(shot_path), is_image=True)

    # 2) page_source + 上下文快照：事后校准定位全靠它
    try:
        base = BasePage(driver)
        src = LOG_DIR / f"{name}_page.html"
        base.dump_page_source(str(src))
        meta = base.dump_webview_meta()
        log.error(f"页面快照: {src}\n上下文: {meta}")
        report.sections.append(("webview", meta))
        report.sections.append(("page_source", str(src)))
        _attach_allure(Path(src), f"page_source {name}", "text/html")
        _attach_html(report, "webview 上下文", meta)
    except Exception as e:
        log.warning(f"页面取证失败: {e}")


# --------------------------------------------------------------------------- 会话信息
def pytest_sessionstart(session):
    log.info("=" * 64)
    log.info(f"被测设备: {'AVD ' + Device.AVD_NAME if Device.USE_APPIUM_AVD else 'UDID ' + Device.UDID}")
    log.info(f"包名/Activity: {Device.APP_PACKAGE} / {Device.APP_ACTIVITY}")
    log.info(f"Appium: {Device.APPIUM_URL}   no_reset={Device.NO_RESET}")
    log.info(f"接口(遗留): {Env.BUYER_API}")
    log.info(f"登录态: {'已注入 token' if Account.TOKEN else '未注入（鉴权域接口用例将 skip）'}")
    log.info("=" * 64)
