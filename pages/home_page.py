# -*- coding: utf-8 -*-
"""首页页面对象（tabbar/首页 + 搜索入口）。

只封装操作，不做业务断言：`is_rendered()` 返回 bool 是「加载判据」，
真正断言 `assert home.is_rendered()` 留在 testcases 里。
"""
from selenium.common.exceptions import TimeoutException

from pages.base_page import BasePage
from pages.routes import HOME, SEARCH
from utils.logger import log


class HomePage(BasePage):
    TAB_NAME = "首页"
    TITLE = HOME

    def open(self) -> "HomePage":
        """进首页 tab（带自愈：被非 tabbar 页面占住或 WebView 槽位被抢走时重启 App）。

        为什么不能靠「home 的 WebView 还在」来短路：
            tab 页的 WebView 会一直驻留，即使前台停在搜索页/详情页（并盖住 tabbar），
            home 的 title 依然存在。判断前台只能看原生 tabbar 是否可见。
        """
        self.dismiss_privacy()
        if not self.ensure_tabbar():
            log.warning("tabbar 不可见（可能被原生弹窗/详情页盖住），重启 App 恢复")
            self.restart_app()
        self.tap_tab(self.TAB_NAME)
        try:
            self.wait_webview(self.TITLE)
        except TimeoutException:
            # 槽位被 navigateTo 页面抢走后 tab 页可能一直白屏，重启是最干净的恢复
            log.warning("首页 WebView 未出现，重启 App 后重试一次")
            self.restart_app()
            self.tap_tab(self.TAB_NAME)
            self.wait_webview(self.TITLE)
        return self

    def is_rendered(self, timeout: float = None, min_bytes: int = 20000) -> bool:
        """首页是否渲染完成。

        判据用 DOM 体积：空骨架约 8KB，真页面 100KB+。
        不用文案判断——首页在活动期会整页换成促销页，文案完全不可预期。
        """
        return self.poll_bool(
            lambda: self.html_size() > min_bytes,
            timeout=timeout or 15, interval=1)

    def has_content(self) -> bool:
        """是否有可见正文（白屏时 body 文本为空）"""
        return len(self.page_text().strip()) >= 10

    def open_search(self) -> "HomePage":
        """点首页搜索入口（u-search 组件）进入搜索页。

        注意：首页活动期营销浮层可能盖住搜索框（已知 OBS：活动期首页营销化），
        点不到时由 SearchPage 的「分类页入口」兜底，这里不做静默 swallow，
        直接把 TimeoutException 抛出去，让调用方决定走哪条路。
        """
        self.to_webview(self.TITLE)
        self.js_click_any(["搜索"], contains=True, timeout=self.element_timeout)
        return self

    def wait_search_page(self) -> str:
        """等待搜索页出现（首页点搜索框后是 navigateTo 跳转）"""
        return self.wait_webview(SEARCH)

    def has_promotion(self) -> bool:
        return "促销" in self.page_text() or "限时" in self.page_text()
