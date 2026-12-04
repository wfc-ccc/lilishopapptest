# -*- coding: utf-8 -*-
"""启动与外壳冒烟（P0）：App 能起、四个 tab 能到、内容能渲染。

这些用例只做「页面可达 + 关键结构存在」，不做业务断言；
目的是在一次提交后 1~2 分钟内告诉你「App 有没有整体崩掉」。
断言全部留在本文件，Page Object 只提供判据（is_rendered / tab_names 等）。
"""
import pytest

from pages.cart_page import CartPage
from pages.home_page import HomePage
from pages.routes import CATEGORY, HOME, MINE
from pages.tab_pages import CategoryPage, MinePage
from settings import Device
from utils.logger import allure_step

pytestmark = [pytest.mark.ui, pytest.mark.smoke]


class TestLaunch:
    def test_cold_start_returns_home(self, app):
        """冷启动后必须回到首页：覆盖「重启 App 也能用」这条最基本的可用性。

        为什么单独一条：session 级 driver + no_reset 会让整套用例跑在同一个进程里，
        App 被系统杀掉/崩掉这种问题只有在冷启动时才会暴露。
        """
        with allure_step("冷启动 App"):
            app.restart_app()
        home = HomePage(app.driver).open()
        with allure_step("校验首页渲染"):
            assert home.is_rendered(), "冷启动后首页 DOM 仍然很小，疑似白屏"
            assert home.has_content(), "首页没有可见文案"


class TestAppShell:
    def test_foreground_is_app(self, app):
        """前台必须是本 App：被系统弹窗/更新框盖住时，后续点击会「点空」而不报错"""
        with allure_step("校验前台 Activity"):
            package = app.current_package()
            assert Device.APP_PACKAGE in package, f"App 不在前台，当前包名: {package!r}"
            assert "PandoraEntry" in app.current_activity(), \
                f"前台 Activity 异常: {app.current_activity()!r}"

    def test_tabbar_has_four_tabs(self, app):
        """底部 tabbar 是原生控件，四项文案必须是 首页/分类/购物车/我的"""
        with allure_step("读取原生 tabbar"):
            names = app.tab_names()
            assert names, "未读到 tabTV 控件，App 可能未启动或包名/控件 id 变了"
            for expect in ("首页", "分类", "购物车", "我的"):
                assert expect in names, f"缺少 tab「{expect}」，实际 {names}"

    def test_contexts_contain_webview(self, app):
        """混合栈前提：必须同时存在 NATIVE_APP 与 WEBVIEW_*"""
        with allure_step("检查上下文列表"):
            contexts = app.driver.contexts
            assert Device.NATIVE in contexts, f"缺少原生上下文: {contexts}"
            assert any(c.startswith("WEBVIEW_") for c in contexts), f"没有 WebView 上下文: {contexts}"


class TestHome:
    def test_home_render(self, home):
        """首页必须渲染出真实内容（uni-app 结构 + 可见文案双判据）"""
        with allure_step("首页内容断言"):
            html = home.page_source()
            assert "uni-page" in html or "uni-swiper" in html, \
                "首页缺少 uni-app 页面结构，可能只渲染了骨架"
            assert home.has_content(), f"首页没有可见文案（可能白屏）: {home.page_text()[:80]!r}"

    def test_home_dom_is_not_skeleton(self, home):
        """骨架页约 8KB，真页面 100KB+，用 DOM 体积兜底判断渲染是否完成"""
        with allure_step("首页 DOM 体积"):
            size = home.html_size()
            assert size > 20000, f"DOM 只有 {size} 字节，疑似 WebView 未渲染完成"


class TestTabSwitch:
    def test_switch_to_category(self, app):
        """分类页：标题必须是 category 路由，且左侧一级分类真实渲染"""
        with allure_step("切到分类"):
            cat = CategoryPage(app.driver).open()
            title = cat.to_webview(CATEGORY)
            assert "category" in title, f"未进入分类页，当前 title={title}"
            assert "商品分类" in cat.page_text(), f"分类页标题缺失: {cat.page_text()[:120]!r}"
            assert any(n in cat.page_text() for n in ("数码办公", "家用电器", "食品饮料")), \
                f"一级分类未渲染: {cat.page_text()[:200]!r}"

    def test_switch_to_cart(self, app):
        """购物车页：未登录应是空态或登录引导，而不是白屏"""
        with allure_step("切到购物车"):
            cart = CartPage(app.driver).open()
            text = cart.page_text()
            assert text.strip(), "购物车页白屏"
            assert cart.has_goods() or cart.is_empty() or cart.need_login() \
                or "购物车" in text, \
                f"购物车页既无空态提示也无登录引导: {text[:150]!r}"

    def test_switch_to_mine(self, app):
        """我的页：固定入口要在（我的订单/优惠券/地址管理/客服…）"""
        with allure_step("切到我的"):
            mine = MinePage(app.driver).open()
            items = mine.menu_items()
            assert len(items) >= 2, \
                f"我的页固定入口缺失过多: {items} / {mine.page_text()[:150]!r}"


class TestStability:
    def test_round_trip_back_to_home(self, app):
        """来回切 tab 后回首页仍能加载——专门抓 handle 复用导致的上下文错乱"""
        with allure_step("tab 往返 分类 → 我的 → 首页"):
            CategoryPage(app.driver).open()
            MinePage(app.driver).open()
            back = HomePage(app.driver).open()
            assert back.is_rendered(), "往返切换后首页加载失败（大概率是 WebView handle 复用）"
            title = back.to_webview(HOME)
            assert "home" in title, f"回首页后 title 异常: {title}"
