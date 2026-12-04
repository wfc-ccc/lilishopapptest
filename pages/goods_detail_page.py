# -*- coding: utf-8 -*-
"""商品详情页页面对象（详情 + SKU 面板 + 加入购物车）。

入口有两种：
    search  ：搜索页结果 → 点第一个商品卡片（受 BUG-006 影响，默认不用）
    category：分类页 → 一级分类列表 → 点第一个商品卡片（默认入口，见 settings.Trade.ENTRY）

SKU 面板说明（uni-app u-popup）：
    规格项没有稳定的 resource-id，class 是模板字面量（uni-app 不会哈希 class），
    所以先按 `[class*="sku"] [class*="item"]` 结构兜底，点不到再退化到「只点确定」——
    部分商品只有一个默认规格，不选也能直接加购。
"""
from typing import Optional

from selenium.common.exceptions import TimeoutException

from pages.base_page import BasePage
from pages.routes import PRODUCT, SEARCH
from pages.search_page import SearchPage
from pages.tab_pages import CategoryPage
from settings import Trade
from utils.logger import log


class GoodsDetailPage(BasePage):
    TITLE = PRODUCT          # 前缀匹配：完整路由随版本可能是 pages/product/goods 等
    ADD_TEXTS = ("加入购物车", "立即购买")

    # ------------------------------------------------------------------ 入口
    def open_from_search(self, keyword: Optional[str] = None) -> "GoodsDetailPage":
        """搜索入口：搜索 → 点第一个商品"""
        SearchPage(self.driver).open().search(keyword or Trade.KEYWORD).wait_result()
        SearchPage(self.driver).open_first_goods()
        self.wait_detail()
        return self

    def open_from_category(self, keyword: Optional[str] = None) -> "GoodsDetailPage":
        """分类入口（默认）：左栏一级 → 右栏二级 → 结果页 → 第一个商品。

        实测（2026-12-03）：点二级分类后跳的是**搜索结果页**（pages/navigation/search），
        不是独立商品列表页；因此这里按结果页结构等价格卡片。

        已知阻断 BUG-006：结果页只渲染排序栏、列表空白（搜索/分类两个入口都空），
        所以本方法在当前版本会抛 TimeoutException——错误文案直接写明缺陷，
        避免后来的人把它当成「选择器写错了」反复调定位。
        """
        cat = CategoryPage(self.driver).open()
        cat.open_first_level(0)
        leaf = cat.open_second_level()
        log.info(f"二级分类「{leaf}」→ 结果页")
        self.wait_webview(SEARCH)
        if not self.poll_bool(self.click_first_price_card, timeout=self.timeout, interval=1):
            raise TimeoutException(
                "分类入口进入的结果页没有可点击的商品卡片（BUG-006：结果页只渲染排序栏，"
                "接口同分类有数据）")
        log.info("已点击分类结果页首个商品")
        self.wait_detail()
        return self

    def open(self) -> "GoodsDetailPage":
        """按配置选择入口（默认 category，规避已知缺陷 BUG-006）"""
        if Trade.GOODS_ID:
            log.info(f"配置了 goods_id={Trade.GOODS_ID}，走搜索入口")
            return self.open_from_search()
        if Trade.ENTRY.lower() == "search":
            return self.open_from_search()
        return self.open_from_category()

    # ------------------------------------------------------------------ 判据
    def wait_detail(self) -> str:
        """等待详情页 WebView 出现（前缀匹配 pages/product）"""
        return self.wait_webview(self.TITLE)

    def detail_loaded(self, timeout: float = None) -> bool:
        """详情是否可用：出现「加入购物车 / 立即购买」任一按钮"""
        def probe():
            try:
                self.to_webview(self.TITLE)
            except TimeoutException:
                return False
            page = self.page_text()
            return any(t in page for t in self.ADD_TEXTS) and "¥" in self.page_source()
        return self.poll_bool(probe, timeout=timeout or self.timeout, interval=1)

    def wait_goods_list(self, timeout: float = None) -> bool:
        """等待商品列表渲染出价格（分类列表页的可用判据）"""
        return self.poll_bool(lambda: "¥" in self.page_source(),
                              timeout=timeout or self.timeout, interval=1)

    def name_snippet(self) -> str:
        """商品名片段，仅用于日志/报告，不参与断言"""
        return " | ".join(self.page_text().splitlines()[:3])[:120]

    # ------------------------------------------------------------------ 加购
    def tap_add_to_cart(self) -> "GoodsDetailPage":
        """点底部「加入购物车」，随后应弹出 SKU/规格面板。

        定位说明：按钮文案带角标时是「加入购物车(2)」，所以用 contains 而不是完全匹配。
        """
        self.to_webview(self.TITLE)
        # 等按钮渲染出来再加购，避免详情页还在骨架阶段就点
        self.wait_text_any(self.ADD_TEXTS)
        self.js_click_any(["加入购物车"], contains=True)
        log.info("点击加入购物车")
        return self

    def wait_sku_panel(self, timeout: float = None) -> bool:
        """等待规格面板出现（面板里一定有「确定」或「请选择」）"""
        return self.poll_bool(
            lambda: any(t in self.page_text() for t in ("确定", "请选择", "选择规格", "库存")),
            timeout=timeout or self.element_timeout, interval=1)

    def choose_first_sku(self, index: Optional[int] = None) -> bool:
        """选第一个可选规格。

        先按结构选择器兜底，再退化到「不选直接确认」：
        单规格商品不需要选，强行找规格反而会失败。
        """
        idx = Trade.SKU_INDEX if index is None else index
        for selector in ("[class*='sku'] [class*='item']",
                         "[class*='sku-item']",
                         "[class*='spec'] [class*='item']"):
            if self.js_click_css(selector, idx):
                log.info(f"已选规格（selector={selector} index={idx}）")
                return True
        log.warning("未匹配到规格选项，按「单规格商品」处理，直接确认")
        return False

    def confirm_sku(self) -> bool:
        """确认规格（「确定」/「加入购物车」/「加入」任一命中即算成功）。

        注意：这里用 js_click_* 单次尝试 + 外层 poll，而不是直接调 js_click_any——
        后者自带轮询，嵌套使用会出现「内部超时把外层轮询打断」的问题。
        """
        def probe():
            if self.js_click_text("确定") or self.js_click_text("加入购物车"):
                return True
            return self.js_click_contains("确定")
        matched = self.poll_bool(probe, timeout=self.element_timeout, interval=0.5)
        if not matched:
            raise TimeoutException(
                "规格面板确认失败（找不到「确定」按钮）。请打开 logs/*_page.html 校准定位")
        return True

    def add_to_cart(self) -> "GoodsDetailPage":
        """完整加购动作：点加购 → 等面板 → 选规格 → 确认"""
        self.tap_add_to_cart()
        self.wait_sku_panel()
        self.choose_first_sku()
        self.confirm_sku()
        # 成功后面板会关闭，「确定」消失即为关闭判据（不依赖 toast 文案，toast 出现时间很短）
        self.poll_bool(lambda: "确定" not in self.page_text(),
                       timeout=self.element_timeout, interval=0.5)
        return self
