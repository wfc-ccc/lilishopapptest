# -*- coding: utf-8 -*-
"""登录链路（P0 冒烟 + P1 回归）。

设计要点：
    - 登录是交易链路的前置，所以只做一次（session 级 logged_in fixture），
      配合 appium:no_reset=True 复用登录态；
    - 用例本身不写「如何登录」，只断言「登录后的状态」——操作在 pages/login_page.py；
    - 每条用例都从首页出发（autouse reset_ui_state 保证），可单独重跑。
"""
import pytest

from pages.login_page import LoginError, LoginPage
from pages.tab_pages import MinePage
from settings import Account
from utils.logger import allure_step

pytestmark = [pytest.mark.ui]


class TestLoginEntry:
    def test_mine_has_login_entry_or_is_logged_in(self, app):
        """未登录必须给出登录入口（否则用户没有转化路径）；已登录则必须有订单入口"""
        with allure_step("我的页登录态结构"):
            mine = MinePage(app.driver).open()
            assert mine.has_login_entry() or mine.is_logged_in(), \
                f"我的页既没有登录入口也没有登录态: {mine.page_text()[:150]!r}"
            assert "我的订单" in (mine.page_text() + mine.page_source()), "我的页缺少订单入口"


@pytest.mark.smoke
@pytest.mark.needs_login
class TestLogin:
    def test_sms_login(self, app, logged_in):
        """短信验证码登录（测试环境验证码固定 111111）。

        logged_in fixture 完成实际登录动作，用例只断言结果——
        这样「登录操作」与「登录是否成功」的职责分开，报告里失败点很清楚。
        """
        with allure_step("校验登录态", f"账号 {Account.MOBILE}"):
            page = LoginPage(app.driver)
            assert page.is_logged_in(), "登录后我的页仍显示登录入口"
            mine = MinePage(app.driver).open()
            assert "退出登录" in (mine.page_text() + mine.page_source()) \
                or "我的订单" in (mine.page_text() + mine.page_source()), \
                "登录后没有出现用户菜单（我的订单/退出登录）"

    def test_login_is_idempotent(self, app, logged_in):
        """重复调用登录流程不应报错，也不应把登录态弄丢（防止用例重跑时第二次失败）"""
        with allure_step("重复登录"):
            page = LoginPage(app.driver)
            page.login(Account.MOBILE, Account.SMS_CODE)
            assert page.is_logged_in(), "二次登录后登录态丢失"


@pytest.mark.regression
class TestLoginGuard:
    def test_login_page_shows_sms_entry(self, app):
        """登录页必须能拿到短信验证码入口（图形码环境会明确报 LoginError，便于定位）"""
        with allure_step("进入登录页"):
            page = LoginPage(app.driver)
            if not MinePage(app.driver).open().has_login_entry():
                pytest.skip("当前已是登录态，无法验证登录页结构")
            try:
                page.open_from_mine()
            except LoginError as e:
                pytest.skip(f"环境要求图形验证码，无法进入短信登录页: {e}")
            text = page.page_text()
            assert any(t in text for t in ("获取验证码", "发送验证码", "验证码")), \
                f"登录页没有验证码入口: {text[:150]!r}"

    def test_graphic_captcha_is_reported_explicitly(self, app):
        """环境启用人机校验时，必须给出可读原因（而不是一句「登录失败」）。

        为什么要真的走一遍登录交互：
            验证码弹窗可能只在点击之后出现，只看登录页静态结构判不出来（早期版本就误报
            「环境未启用图形验证码」，实际点了才弹拼图）；但有的环境一进登录页就挂图形码，
            所以进页面这一步同样要纳入 try 范围——两种拦截时机都要给出可读提示。
        路径：进入登录页 → 填手机号 → 勾协议（不勾点按钮是静默失败）→ 点「获取验证码」
             → wait_sms_sent 检测到「拖动滑块/完成拼图」→ 抛 LoginError。
        环境没启用人机校验属于正常态，skip 即可，本用例不承担该职责。
        """
        with allure_step("图形验证码检测"):
            page = LoginPage(app.driver)
            if not MinePage(app.driver).open().has_login_entry():
                pytest.skip("当前已是登录态，无法触发登录页人机校验")
            try:
                page.open_from_mine()  # 部分环境一进登录页就要求图形码，必须一起纳入
                # 定位说明：只看可见输入框，第 0 个是手机号（页面共 4 个 input，2 个属于隐藏的密码表单）
                page.fill_input(0, Account.MOBILE)
                page.agree_protocols()
                page.js_click_any(["获取验证码", "获取短信验证码"], contains=True,
                                  timeout=page.element_timeout)
                page.wait_sms_sent()
            except LoginError as e:
                msg = str(e)
                # 断言只校验「提示是否可读、是否指向正确处理办法」，不绑定具体文案
                assert "图形验证码" in msg or "滑动拼图" in msg, f"验证码提示不可读: {msg}"
                assert "no_reset" in msg or "关闭人机校验" in msg, \
                    f"提示没给出处理办法，值班同学看了一脸懵: {msg}"
                return
            pytest.skip("环境未启用人机校验（正常态，无需此兜底提示）")
