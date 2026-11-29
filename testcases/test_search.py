# -*- coding: utf-8 -*-
"""搜索链路（P0 冒烟 + P1 回归），关键词矩阵来自 data/search_keywords.yaml。

参数化说明：
    - 数据在 yaml，加词只改数据不改代码；
    - `smoke: true` 的词打进 smoke 集（用一个有代表性的词跑主流程），
      其余词只在 regression 里跑，避免冒烟集因为关键词矩阵膨胀而变慢；
    - 每条用例自己完成「首页 → 搜索页 → 提交 → 结果态」，不依赖上一条的状态。
"""
import pytest

from pages.search_page import SearchPage
from utils.data_loader import load_yaml_list
from utils.logger import allure_step

pytestmark = [pytest.mark.ui]

# collect 阶段就读取并校验数据（写错会在 --collect-only 直接报错）
_SEARCH_CASES = load_yaml_list("search_keywords")


def _case_params():
    """把 yaml 用例转成 pytest 参数，并按 smoke 字段挂 marker"""
    params = []
    for case in _SEARCH_CASES:
        marks = [pytest.mark.smoke] if case.get("smoke") else [pytest.mark.regression]
        params.append(pytest.param(case["keyword"], id=case["id"], marks=marks))
    return params


class TestSearch:
    @pytest.mark.parametrize("keyword", _case_params())
    def test_search_by_keyword_reaches_result(self, app, keyword):
        """输入关键词回车后必须进入结果页（顶部出现「综合排序」排序栏）

        判据只看「结果态」而不是商品数量：
            商品数量/内容每天在变，且当前有已知缺陷 BUG-006（列表空白），
            把数量写进主流程断言，会把「页面没跳」和「没数据」混成一个错误。
        """
        with allure_step(f"搜索关键词: {keyword}"):
            page = SearchPage(app.driver).open()
            page.search(keyword)
            assert page.wait_result(), \
                f"回车后未进入结果页（20s 内没有排序栏），当前文本: {page.page_text()[:120]!r}"

    def test_search_page_renders_hot_words(self, app):
        """搜索页热搜词来自接口 hot-words，是「页面真的取到数」的证据"""
        with allure_step("搜索页热搜词"):
            page = SearchPage(app.driver).open()
            words = page.hot_words()
            assert len(words) >= 2, f"热搜词未渲染: {words}"

    @pytest.mark.xfail(
        reason="BUG-006 已知缺陷：结果页只渲染排序栏，商品列表为空（接口同词返回 979 条）",
        strict=False)
    def test_search_result_has_goods(self, app):
        """搜索结果页应展示商品卡片（价格符号是卡片渲染的最小证据）。

        实测：接口 /goods/goods/search?keyword=手机 返回 total=979，
        但 App 结果页 18s 内 DOM 无任何价格符号；缺陷修复后本用例会自动 xpass。
        """
        with allure_step("结果列表渲染校验"):
            page = SearchPage(app.driver).open()
            page.search("手机")
            assert page.wait_result(), "未进入结果页"
            assert page.result_has_goods(), \
                f"结果页无商品数据，DOM {page.html_size()} 字节仅含筛选栏"
