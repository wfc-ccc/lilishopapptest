# -*- coding: utf-8 -*-
"""搜索页页面对象。

实测结论（v4.5.4 + Android 11）：
  - 路由 pages/navigation/search；进入方式有两个：首页搜索框、分类页「搜索商品」；
  - 页内只有一个 input[type=search]，**没有搜索按钮**，回车才是唯一提交动作；
  - 提交后同一个 WebView 内变成结果页（title 不变），顶部出现「综合排序/销量/价格/筛选」。

已知缺陷 BUG-006：输入关键词后结果列表区空白（接口同词返回 979 条）。
    所以 `result_has_goods()` 只作为判据返回 bool，用例里用 xfail 固化，
    交易链路默认改走分类页入口（settings.Trade.ENTRY），不把已知缺陷传染给主流程。
"""
from selenium.common.exceptions import TimeoutException

from pages.base_page import BasePage
from pages.home_page import HomePage
from pages.routes import SEARCH
from pages.tab_pages import CategoryPage
from utils.logger import log


class SearchPage(BasePage):
    TITLE = SEARCH
    RESULT_BAR = "综合排序"

    # 热搜词的固定结构：keywordBox > wes（点错会点到 input 的 placeholder，
    # 因为 placeholder 文案与第一个热搜词完全相同，表现为「点了没反应」）
    HOT_WORD_SELECTOR = "[class*='keywordBox'] [class*='wes']"

    # ------------------------------------------------------------------ 入口
    def open_from_home(self) -> "SearchPage":
        """首页搜索框 → 搜索页"""
        HomePage(self.driver).open().open_search()
        self.wait_webview(self.TITLE)
        return self

    def open_from_category(self) -> "SearchPage":
        """分类页「搜索商品」→ 搜索页（活动期首页被营销浮层覆盖时的稳定入口）"""
        CategoryPage(self.driver).open().open_search_entry()
        self.wait_webview(self.TITLE)
        return self

    def open(self) -> "SearchPage":
        """默认入口：首页优先，点不到再退分类页。

        这里允许入口级兜底（两个入口都是真实用户路径），
        但页面匹配仍然严格——进错了页面必须报错，不能靠兜底掩盖。
        """
        try:
            return self.open_from_home()
        except TimeoutException as e:
            log.warning(f"首页搜索入口不可用（{e}），改用分类页入口")
            return self.open_from_category()

    # ------------------------------------------------------------------ 搜索动作
    def hot_words(self) -> list:
        """热搜词：优先按 keywordBox 结构读，读不到再退化为整页文本拆分"""
        words = self.js_texts(self.HOT_WORD_SELECTOR)
        if words:
            return [w.strip() for w in words if w.strip()]
        text = self.page_text()
        noise = {"取消", "热门搜索", "清空搜索历史", "搜索", ""}
        return [line.strip() for line in text.splitlines() if line.strip() not in noise]

    def search(self, keyword: str) -> "SearchPage":
        """输入关键词并回车提交（App 里没有搜索按钮，回车是唯一入口）"""
        self.to_webview(self.TITLE)
        self.fill_input(0, keyword)
        # 定位说明：取第 0 个 input 提交（页内仅一个搜索框），回车而不是找按钮
        self.enter(self.inputs()[0])
        log.info(f"搜索提交: {keyword}")
        return self

    def search_hot_word(self, word: str) -> "SearchPage":
        """点热搜词（输入事件的另一条路径，用于验证「点词」也能进结果页）

        定位说明：必须限定在 keywordBox 内点。全页按文本点会命中输入框的同名
        placeholder（页面首个热搜词就显示在 placeholder 里），点了没有提交动作。
        """
        self.to_webview(self.TITLE)
        if not self.js_click_css_text(self.HOT_WORD_SELECTOR, word):
            raise TimeoutException(f"热搜词「{word}」点不到，当前列表: {self.hot_words()}")
        log.info(f"点击热搜词: {word}")
        return self

    # ------------------------------------------------------------------ 结果判据
    def wait_result(self, timeout: float = None) -> bool:
        """等待进入结果态：顶部排序栏出现。

        判据选「综合排序」而不是商品数量：
            排序栏是结果页独有的结构，商品数量受数据影响（且当前有 BUG-006），
            用后者做判据会把「页面没跳转」和「没数据」混在一起。
        """
        return self.poll_bool(lambda: self.RESULT_BAR in self.page_text(),
                              timeout=timeout or self.timeout, interval=1)

    def result_has_goods(self) -> bool:
        """结果页是否真的渲染出商品卡片。

        判据用 page_source 里的 ¥ 符号：商品卡片在虚拟列表里，
        innerText 只含排序栏，page_source 才拿得到卡片节点。
        """
        return "¥" in self.page_source()

    def result_goods_count(self) -> int:
        """DOM 里出现 ¥ 的节点数（大致等于渲染出的价格标签数量）"""
        return self.count_contains("¥")

    def open_first_goods(self) -> None:
        """点结果页第一个商品卡片（价格文本定位，见 BasePage.click_first_price_card）"""
        self.to_webview(self.TITLE)
        if not self.poll_bool(self.click_first_price_card, timeout=self.timeout, interval=1):
            raise TimeoutException(
                "结果页没有可点击的商品卡片（已知缺陷 BUG-006：列表空白）")
        log.info("已点击结果页首个商品")
