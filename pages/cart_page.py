# -*- coding: utf-8 -*-
"""购物车页面对象（tabbar/购物车）。

与分类/我的 同属 tabbar 页，所以继承 TabPage 复用「进 tab 页」的自愈逻辑。
真正的业务断言（有没有商品、金额对不对）留在 testcases。
"""
from selenium.common.exceptions import TimeoutException

from pages.routes import CART
from pages.tab_pages import TabPage
from utils.logger import log


class CartPage(TabPage):
    TAB_NAME = "购物车"
    TITLE = CART

    # 空态文案（不同版本出现过多种写法，集中在这里维护）
    EMPTY_TEXTS = ("购物车还是空的", "空空如也", "去逛逛", "暂无商品", "随便逛逛", "购物车里还没有商品")

    # ------------------------------------------------------------------ 判据
    def is_empty(self) -> bool:
        text = self.page_text()
        return any(k in text for k in self.EMPTY_TEXTS)

    def need_login(self) -> bool:
        """未登录时购物车会引导登录"""
        text = self.page_text()
        return "登录" in text and ("请先登录" in text or "立即登录" in text)

    def has_goods(self) -> bool:
        """购物车里有商品：DOM 出现价格符号（商品卡片在列表容器里，innerText 取不全）"""
        return "¥" in self.page_source()

    def goods_count(self) -> int:
        """渲染出的价格标签数量（近似商品行数，用于「至少有一件」这类软断言）"""
        return self.count_contains("¥")

    def total_amount(self) -> str:
        """购物车合计金额文本片段，仅用于日志/报告"""
        for line in self.page_text().splitlines():
            if "合计" in line or "¥" in line:
                return line.strip()[:60]
        return ""

    # ------------------------------------------------------------------ 操作
    def wait_goods(self, timeout: float = None) -> bool:
        """等待购物车列表渲染出商品（加购后回到本页时用）"""
        return self.poll_bool(lambda: self.has_goods(), timeout=timeout or self.timeout, interval=1)

    def select_all(self) -> None:
        """勾选全选。

        ⚠️ 坑位提示：购物车默认可能已全选，再点一次会**取消**全选，
        导致「结算」按钮变灰、点了没反应。所以这里先判断是否已有选中态。
        """
        self.to_webview(self.TITLE)
        text = self.page_text()
        if "已选" in text:
            # 文案里出现「已选(n)」说明已经是选中态，直接返回，避免点成取消全选
            return
        self.js_click_any(["全选"], contains=True, timeout=self.element_timeout)

    def settle(self) -> None:
        """点「结算」，随后应进入订单确认页。

        定位说明：按钮文案可能带数量「结算(2)」，所以用 contains 匹配。
        """
        self.to_webview(self.TITLE)
        self.js_click_any(["结算"], contains=True, timeout=self.element_timeout)
        log.info("点击购物车结算")

    def open_goods(self, index: int = 0) -> None:
        """点购物车里第 index 个商品（价格文本向上找容器），用于「购物车 → 详情」回流验证"""
        self.to_webview(self.TITLE)
        if not self.poll_bool(self.click_first_price_card, timeout=self.timeout, interval=1):
            raise TimeoutException("购物车里没有可点击的商品卡片")
        log.info(f"已点击购物车第 {index + 1} 个商品")

    def remove_all(self) -> None:
        """清空购物车（可选前置）：编辑 → 全选 → 删除。

        说明：不同版本入口文案不一，找不到就跳过（清理失败不该让用例失败），
        但会打 warning 方便排查「加购后数量越来越多」的脏数据问题。
        """
        self.to_webview(self.TITLE)
        if self.is_empty():
            return
        try:
            self.js_click_any(["编辑", "管理"], timeout=5)
            self.js_click_any(["全选"], contains=True, timeout=5)
            self.js_click_any(["删除", "移除"], contains=True, timeout=5)
            self.js_click_any(["确定", "确认删除"], timeout=5)
            log.info("已尝试清空购物车")
        except TimeoutException:
            log.warning("清空购物车入口未找到，跳过清理（不影响后续断言）")
