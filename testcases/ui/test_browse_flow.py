# -*- coding: utf-8 -*-
"""浏览链路（P1 回归）：分类左栏 / 右栏 / 二级分类跳转 / 我的订单拦截 / 热搜词点击。

为什么补这一组：
    现有 UI 用例集中在「启动 / tab 切换 / 搜索 / 交易」，浏览链路只有交易前置在跑，
    没有独立断言——列表页空白、订单页不拦登录这类问题会被糊成「加购失败」，定位成本高。

本文件的两处「故意红」：
    - `test_category_result_page_renders_goods`：BUG-006（结果页列表空白）在分类入口同样复现，
      用 xfail 固化，缺陷修好会自动 xpass；
    - `test_mine_order_entry_requires_login`：BUG-013（未登录可直达订单页且无登录提示），
      同样 xfail。
    其余用例都要真实通过，不做「跑不通就标 xfail」的偷懒。
"""
import pytest
from selenium.common.exceptions import TimeoutException

from pages.routes import SEARCH
from pages.search_page import SearchPage
from pages.tab_pages import CategoryPage, MinePage
from utils.logger import allure_step

pytestmark = [pytest.mark.ui, pytest.mark.regression]


class TestCategoryPage:
    def test_left_rail_lists_first_levels(self, app):
        """左栏必须给出多个一级分类，且不重复（重复说明聚合接口返回了脏数据）"""
        with allure_step("读取一级分类"):
            cat = CategoryPage(app.driver).open()
            cat.to_webview(cat.TITLE)
            names = cat.first_level_names()
            assert len(names) >= 3, f"一级分类过少: {names} / {cat.page_text()[:150]!r}"
            assert len(set(names)) == len(names), f"一级分类重复: {names}"
            # 页头不能混进来：早期实现就是把它当成第一个分类点掉的
            assert "商品分类" not in names, f"页头标题被当成分类: {names}"

    def test_click_first_level_expands_second_level(self, app):
        """点一级分类后，右栏必须展开二级分类宫格（否则分类页就是个死页面）"""
        with allure_step("点一级 → 看右栏"):
            cat = CategoryPage(app.driver).open()
            level1 = cat.open_first_level(0)
            groups = cat.second_level_groups()
            tiles = cat.second_level_names()
            assert tiles, f"点了一级分类「{level1}」后右栏没有二级分类，分组标题: {groups}"
            assert len(tiles) >= 3, f"二级分类过少: {tiles[:10]}"


class TestCategoryToResult:
    def test_second_level_opens_result_page(self, app):
        """点二级分类应进入结果页（顶部出现排序栏），路由是 pages/navigation/search"""
        with allure_step("一级 → 二级 → 结果页"):
            cat = CategoryPage(app.driver).open()
            cat.open_first_level(0)
            leaf = cat.open_second_level()
            page = SearchPage(app.driver)
            title = page.wait_webview(SEARCH)
            assert page.wait_result(), \
                f"点二级「{leaf}」后没进结果页（无排序栏），title={title}"

    @pytest.mark.xfail(reason="BUG-006 已知缺陷：结果页只渲染排序栏，商品列表空白（分类入口同样命中）",
                       strict=False)
    def test_category_result_page_renders_goods(self, app):
        """分类入口的结果页也必须渲染商品卡片，不能只有一排排序按钮"""
        with allure_step("分类结果页商品渲染"):
            cat = CategoryPage(app.driver).open()
            cat.open_first_level(0)
            cat.open_second_level()
            page = SearchPage(app.driver)
            page.wait_webview(SEARCH)
            assert page.wait_result(), "未进入结果页"
            assert page.result_has_goods(), \
                f"结果页 DOM {page.html_size()} 字节，无任何价格节点（列表空白）"


class TestMineOrderGuard:
    @pytest.mark.xfail(reason="BUG-013 未登录点「我的订单」直接进入订单页，只显示空列表、不提示登录",
                       strict=False)
    def test_mine_order_entry_requires_login(self, app):
        """未登录点「我的订单」必须引导登录：直接展示空订单列表会让用户误以为没有订单"""
        with allure_step("我的页点我的订单"):
            mine = MinePage(app.driver).open()
            if mine.is_logged_in():
                pytest.skip("当前已是登录态，无法验证未登录拦截")
            assert mine.has_login_entry(), "未登录状态却没有登录入口，判据要重新校准"
            try:
                mine.js_click_any(["我的订单"], contains=True, timeout=mine.element_timeout)
            except TimeoutException:
                pytest.fail("我的页点不到「我的订单」入口，页面结构可能变了")

            def has_login_prompt() -> bool:
                try:
                    titles = [t for _, t in mine.webview_titles()]
                except Exception:
                    return False
                if any("passport/login" in t for t in titles):
                    return True
                for handle, title in mine.webview_titles():
                    if "myOrder" in title:
                        app.driver.switch_to.window(handle)
                        return any(k in mine.page_text() for k in ("请先登录", "登录后查看", "登录查看"))
                return False

            assert mine.poll_bool(has_login_prompt, timeout=15, interval=1), \
                "未登录点「我的订单」没有任何登录提示，直接进入了空列表"


class TestHotWordEntry:
    def test_tap_hot_word_opens_result(self, app):
        """点热搜词是搜索的第二条入口（第一条是手输回车），同样必须进结果态

        定位注意：关键词列表的容器是 keywordBox，页面第一个热搜词还会出现在
        输入框 placeholder 里；按全页文本点会点到 placeholder，表现为「点了没反应」。
        """
        with allure_step("搜索页点热搜词"):
            page = SearchPage(app.driver).open()
            words = page.hot_words()
            target = next((w for w in words if len(w.strip()) >= 2), None)
            assert target, f"搜索页没有可点击的热搜词: {words}"
            page.search_hot_word(target)
            assert page.wait_result(), \
                f"点热搜词「{target}」后未进入结果页，当前文本: {page.page_text()[:120]!r}"
