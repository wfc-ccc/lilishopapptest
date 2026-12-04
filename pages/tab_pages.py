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
    """分类页：左侧一级分类 + 右侧二级分类宫格 + 顶部「搜索商品」入口。"""
    TAB_NAME = "分类"
    TITLE = CATEGORY

    # 结构定位（uni-app 的 class 是模板字面量，不哈希，可稳定命中）：
    #   左栏：content > left-aside > f-item
    #   右栏：s-list（二级分组标题） > t-list > t-item（具体二级分类）
    FIRST_LEVEL_SELECTOR = "[class*='left-aside'] [class*='f-item']"
    SECOND_GROUP_SELECTOR = "[class*='s-list'] [class*='s-item']"
    SECOND_TILE_SELECTOR = "[class*='t-list'] [class*='t-item']"

    # 整页文本兜底时的噪音词：页头标题、搜索入口、tab 文案
    # （早期实现漏了「商品分类」，导致 first_level_names()[0] 返回页头，
    #   点下去是点标题，表现为「分类点了没反应」）
    NOISE = {"分类", "商品分类", "搜索", "搜索商品", ""}

    def first_level_names(self) -> list:
        """一级分类名称：优先读左栏结构，读不到再退化为整页文本拆分"""
        names = self.js_texts(self.FIRST_LEVEL_SELECTOR)
        if names:
            return names
        lines = [line.strip() for line in self.page_text().splitlines()]
        return [line for line in lines if line and line not in self.NOISE]

    def second_level_names(self) -> list:
        """右侧二级分类名称（点了一级分类之后才有内容）"""
        names = self.js_texts(self.SECOND_TILE_SELECTOR)
        # t-item 里可能连图标 alt 一起返回，取第一行作为分类名
        return [n.splitlines()[0].strip() for n in names if n.strip()]

    def second_level_groups(self) -> list:
        """右侧分组标题（手机通讯/摄影摄像…），用来确认右栏整体结构"""
        return self.js_texts(self.SECOND_GROUP_SELECTOR)

    def open_first_level(self, index: int = 0) -> str:
        """点左栏第 index 个一级分类，返回分类名（右侧应展开二级宫格）"""
        self.to_webview(self.TITLE)
        names = self.first_level_names()
        if not names:
            raise TimeoutException("分类页没有渲染出任何一级分类")
        if not self.js_click_css(self.FIRST_LEVEL_SELECTOR, index):
            raise TimeoutException(f"点不到左栏第 {index + 1} 个一级分类: {names[:3]}")
        log.info(f"点击一级分类: {names[index]}")
        return names[index]

    def open_second_level(self, name: str = None) -> str:
        """点右侧某个二级分类（默认第一个），返回分类名。

        实测：二级分类点击后跳转的是**搜索结果页**（pages/navigation/search），
        不是独立的商品列表页——所以后续断言应该按结果页的结构写。
        """
        self.to_webview(self.TITLE)
        names = self.second_level_names()
        target = name or (names[0] if names else "")
        if not target:
            raise TimeoutException("右侧没有渲染出二级分类（一级分类可能没点开）")
        if not self.js_click_css_text(self.SECOND_TILE_SELECTOR, target):
            raise TimeoutException(f"点不到二级分类: {target}")
        log.info(f"点击二级分类: {target}")
        return target

    def open_first_category(self) -> None:
        """兼容旧调用：点第一个一级分类（不再用整页文本猜第一项）"""
        self.open_first_level(0)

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
