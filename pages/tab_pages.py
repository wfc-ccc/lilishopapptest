# -*- coding: utf-8 -*-
"""tabbar 页：分类 / 我的。

（购物车单独成 pages/cart_page.py，因为它的操作最多：全选、结算、清空）

TabPage 提供「进 tab 页」的通用逻辑：
    隐私弹窗 → 确认在 tabbar → 点 tab → 等目标路由。
    若目标路由等不到（典型原因：WebView 槽位被 navigateTo 页面抢占导致白屏），
    重启 App 自愈一次——这样用例才能真正做到「不依赖执行顺序」。
"""
from selenium.common.exceptions import TimeoutException

from pages.base_page import BasePage
from pages.routes import CATEGORY, MINE
from utils.logger import log


class TabPage(BasePage):
    TAB_NAME = ""
    TITLE = ""

    def open(self) -> "TabPage":
        """进本页（带一次自愈重试）"""
        self.dismiss_privacy()
        if not self.ensure_tabbar():
            log.warning(f"{self.TAB_NAME}: tabbar 不可见，重启 App")
            self.restart_app()
        self.tap_tab(self.TAB_NAME)
        try:
            self.wait_webview(self.TITLE)
        except TimeoutException:
            log.warning(f"{self.TAB_NAME}: 未等到路由 {self.TITLE}，重启 App 后重试")
            self.restart_app()
            self.tap_tab(self.TAB_NAME)
            self.wait_webview(self.TITLE)
        return self

    def is_loaded(self, timeout: float = None, min_bytes: int = 8000,
                  keywords=()) -> bool:
        """页面是否渲染完成：DOM 体积 + 可选关键字双判据"""
        def probe():
            try:
                self.to_webview(self.TITLE)
            except TimeoutException:
                return False
            html = self.page_source()
            return len(html) > min_bytes and (not keywords or any(k in html for k in keywords))
        return self.poll_bool(probe, timeout=timeout or 15, interval=1)


class CategoryPage(TabPage):
    """分类页：左侧一级分类 + 顶部「搜索商品」入口（搜索链路最稳的入口）"""
    TAB_NAME = "分类"
    TITLE = CATEGORY

    def first_level_names(self) -> list:
        """一级分类名称（取左侧列表的可点击文本，去掉固定文案）"""
        noise = {"分类", "搜索", "搜索商品", ""}
        lines = [line.strip() for line in self.page_text().splitlines()]
        return [line for line in lines if line and line not in noise]

    def open_search_entry(self) -> None:
        """点分类页的「搜索」入口。

        为什么搜索链路从分类页进，而不是首页搜索框：
            首页活动期整页营销化，搜索框常被浮层盖住（缺陷 OBS-2）；
            分类页的搜索入口位置固定，更稳。
        """
        self.to_webview(self.TITLE)
        # 定位说明：文本定位（优先级 3）——u-search 组件的 class 会随版本变，文本稳定
        self.js_click_any(["搜索商品", "搜索"], contains=True,
                          timeout=self.element_timeout)

    def open_first_category(self) -> None:
        """点第一个一级分类，进入商品列表（交易链路的入口）"""
        self.to_webview(self.TITLE)
        names = self.first_level_names()
        if not names:
            raise TimeoutException("分类页没有渲染出任何一级分类")
        # 定位说明：一级分类名不可预知，只能用「第一个可点击文本」，属于结构兜底
        self.tap_text(names[0], timeout=self.element_timeout)


class MinePage(TabPage):
    """我的页：登录入口 / 登录态判据 / 固定菜单"""
    TAB_NAME = "我的"
    TITLE = MINE

    # 未登录时出现的入口文案（实测三种版本都出现过）
    LOGIN_ENTRY_TEXTS = ("登录/注册", "立即登录", "点击登录")

    def has_login_entry(self) -> bool:
        text = self.page_text()
        return any(t in text for t in self.LOGIN_ENTRY_TEXTS)

    def is_logged_in(self) -> bool:
        """登录态判据：有「退出登录」或「我的订单」且没有登录入口"""
        text = self.page_text() + self.page_source()
        if "退出登录" in text:
            return True
        return ("我的订单" in text) and not self.has_login_entry()

    def menu_items(self) -> list:
        """我的页固定入口，作为 UI 结构回归的锚点（实测这些文案稳定存在）"""
        expected = ["我的订单", "优惠券", "地址管理", "我的足迹", "设置"]
        text = self.page_text() + self.page_source()
        return [i for i in expected if i in text]

    def open_login_entry(self) -> None:
        """点登录入口进入登录页（文案有多个版本，集中在这里维护）"""
        self.to_webview(self.TITLE)
        self.js_click_any(list(self.LOGIN_ENTRY_TEXTS), timeout=self.element_timeout)
