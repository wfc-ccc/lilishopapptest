# -*- coding: utf-8 -*-
"""登录页页面对象（手机号 + 短信验证码登录）。

实测结构（v4.5.4 + Android 11，2026-11 复核）：
    路由   pages/passport/login[N]
    文案   欢迎登录 / 请输入手机号 (11位) / 获取验证码 / 帐号密码登录
    输入框  uni-app u-input 渲染成真实 <input>，**共 4 个**：短信表单 2 个 + 密码表单 2 个（隐藏）
           → 填值必须只看可见输入框，否则会把验证码填进隐藏的密码框

测试环境约束：
    短信验证码固定 111111（data/app.yaml: account.sms_code）；
    若环境启用图形验证码，这里明确抛 LoginError（图形码属人机边界，交人工或 OCR）。

登录态复用：
    session 级 fixture 只登录一次，配合 appium:no_reset=True，
    后续购物车/结算/下单用例直接复用，不重复发短信。
"""
from selenium.common.exceptions import TimeoutException

from pages.base_page import BasePage
from pages.routes import LOGIN
from pages.tab_pages import MinePage
from utils.logger import log


class LoginError(Exception):
    """登录流程失败（业务前置不满足，用例应直接 error 而不是 skip）"""


# 人机校验的统一提示文案。两条抛错路径（一进登录页就被拦 / 点「获取验证码」后被拦）
# 共用同一份说法，避免同一个环境问题在不同阶段给出不同措辞，用例与值班同学都要重新猜。
CAPTCHA_HINT = (
    "环境启用滑动拼图/图形验证码，短信登录无法自动化。处理方式："
    "① 人工登录一次，配合 appium:no_reset=True 复用登录态；"
    "② 或让测试环境对自动化账号关闭人机校验"
)


class LoginPage(BasePage):
    TITLE = LOGIN

    # 登录页独有文案：不能只写「登录」（我的页也有「登录/注册」，会误判成已在登录页）
    PAGE_TEXTS = ("获取验证码", "请输入手机号", "帐号密码登录", "验证码")
    # 点「获取验证码」后的倒计时/重发文案，用它判断短信已下发
    SENT_TEXTS = ("重新获取", "s后", "秒后", "已发送")
    SUBMIT_TEXTS = ("登录", "登 录", "立即登录", "确认登录")
    # 图形/滑块验证码相关文案：出现即判定环境需要人工过码（自动化到此为止）
    CAPTCHA_TEXTS = ("图形验证码", "图片验证码", "看不清", "拖动滑块", "完成拼图", "刷新拼图")
    # 「同意协议」勾选框：实测是 u-checkbox 的圆形图标（18×18），
    # 不勾就直接点「获取验证码」→ 按钮不发短信也不报错，是纯静默失败
    AGREE_SELECTOR = ".u-checkbox__icon-wrap"

    # ------------------------------------------------------------------ 登录态
    def is_logged_in(self) -> bool:
        """当前是否已登录：以「我的页」为判据（有退出登录/我的订单且无登录入口）"""
        return MinePage(self.driver).open().is_logged_in()

    # ------------------------------------------------------------------ 入口
    def open_from_mine(self) -> "LoginPage":
        """我的页 → 点登录入口 → 等登录页 WebView"""
        mine = MinePage(self.driver).open()
        if not mine.has_login_entry():
            log.info("已是登录态，跳过登录页")
            return self
        mine.open_login_entry()
        self.wait_login_page()
        return self

    def wait_login_page(self, timeout: float = None) -> bool:
        """等待登录页就绪（严格按路由切窗口，再校验内容）。

        顺序很重要：
            先按 title 切到 pages/passport/login，再读文本；
            否则读的是「我的」页文本（里面也有「登录/注册」，会导致假判 + 后续找不到输入框）。
        """
        self.wait_webview(self.TITLE, timeout=timeout)

        def probe():
            page = self.page_text()
            if any(t in page for t in self.CAPTCHA_TEXTS):
                raise LoginError("登录页要求图形验证码。" + CAPTCHA_HINT)
            return any(t in page for t in self.PAGE_TEXTS)
        return self.poll_bool(probe, timeout=timeout or self.element_timeout, interval=1)

    # ------------------------------------------------------------------ 协议勾选
    def agree_protocols(self) -> bool:
        """勾选「同意《隐私协议》《用户协议》」。

        为什么不勾会「点了没反应」：
            登录页把「获取验证码」做成受勾选框控制的按钮，未勾选时点击事件直接被忽略，
            既不 toast 也不变灰 —— 表现就是"点了没反应"，很容易被误判成脚本点空。
        """
        agreed = self.js_click_css(self.AGREE_SELECTOR)
        if agreed:
            log.info("已勾选同意协议")
        else:
            log.warning("未找到协议勾选框，可能当前版本已默认勾选")
        return agreed

    def wait_sms_sent(self, timeout: float = None) -> bool:
        """点「获取验证码」后确认短信已下发。

        判据（任一命中即可）：出现第 2 个可见输入框，或按钮文案进入倒计时（重新获取 / 60s）。
        被人机校验拦住（拖动滑块）时**直接抛 LoginError**，不要 Retry 到超时——
        那不是时序问题，再等 15 秒也不会自己好。
        """
        def probe():
            page = self.page_text()
            if any(t in page for t in self.CAPTCHA_TEXTS):
                raise LoginError(CAPTCHA_HINT)
            return len(self.visible_inputs()) >= 2 \
                or any(t in page for t in self.SENT_TEXTS)
        return self.poll_bool(probe, timeout=timeout or self.element_timeout, interval=1)

    # ------------------------------------------------------------------ 登录
    def login(self, mobile: str, sms_code: str, timeout: float = None) -> "LoginPage":
        """完整登录流程：填手机号 → 勾协议 → 获取验证码 → 填验证码 → 提交 → 校验登录态"""
        # 顺序很关键：先判断登录态，再打开登录页。
        # 反过来（先 open_from_mine 再 is_logged_in）会在判断时把「我的」页拉回前台，
        # 登录页窗口被挤掉，紧接着的 wait_login_page 就会等一个已经不存在的页面。
        if self.is_logged_in():
            return self
        self.open_from_mine()

        self.wait_login_page()

        # 定位说明：只看可见输入框，第 0 个是手机号（maxlength=11 / type=number）
        self.fill_input(0, mobile)
        self.agree_protocols()
        self.js_click_any(["获取验证码", "获取短信验证码"], contains=True,
                          timeout=self.element_timeout)

        # 验证码框有两种时序：一直可见（4 个 input 里第 2 个），或点完才出现
        if not self.wait_sms_sent():
            log.warning("未检测到验证码输入框/倒计时，仍尝试填写（测试环境可能直接回填 111111）")

        try:
            self.fill_input(1, sms_code)
        except TimeoutException:
            # 兜底：个别版本验证码框 placeholder 含「验证码」
            log.warning("第 2 个可见输入框不可用，改用 placeholder 兜底")
            self.fill_by_placeholder("验证码", sms_code)

        self.js_click_any(list(self.SUBMIT_TEXTS), contains=False,
                          timeout=self.element_timeout)
        self.wait_logged_in(timeout=timeout)
        return self

    def wait_logged_in(self, timeout: float = None) -> bool:
        """登录结果校验：切到「我的」页看是否出现退出登录/我的订单"""
        MinePage(self.driver).open()
        ok = self.poll_bool(lambda: MinePage(self.driver).is_logged_in(),
                            timeout=timeout or 20, interval=1)
        if not ok:
            raise LoginError(
                "登录失败：我的页仍显示登录入口。常见原因："
                "① 验证码过期/错误（测试环境应为 111111）；"
                "② 账号被限制；③ 页面文案改版导致 submit 未命中（见 logs/*_page.html）")
        log.info("登录成功")
        return ok
