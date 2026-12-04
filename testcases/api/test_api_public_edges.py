# -*- coding: utf-8 -*-
"""公开接口的边界契约：参数被忽略时不能改变语义。

挑这三类，是因为它们都「不报错」，静默出错最难查：
    1. 未知 query 参数 —— 网关/前端拼错参数名时，接口应当照旧工作，而不是把结果打乱；
    2. hot-words 的 count —— 文档承诺限制条数，实际是否生效只有对比才知道；
    3. 分类 id 非法/不存在 —— 必须返回空，不能退化成「一级分类」把整棵树倒出来。
"""
import pytest

from api.lilishop_client import is_ok, records_of
from utils.logger import step

pytestmark = [pytest.mark.api, pytest.mark.p2]

INVALID_CATEGORY_IDS = ["abc", "999999999999999999", "-1"]
CATEGORY_IDS_DESC = ["non-numeric", "not-exist", "negative"]


class TestUnknownParams:
    def test_unknown_query_params_are_ignored(self, api):
        """拼错的参数名不得影响结果：total 与首条商品都要与基线一致"""
        step("search 带未知参数 foo=bar")
        base = api.search_goods(page=1, size=10)
        noisy = api.json("GET", "/goods/goods/search",
                         params={"pageNumber": 1, "pageSize": 10, "foo": "bar", "baz": "1"})
        assert is_ok(base) and is_ok(noisy), "带未知参数导致接口失败"

        b_res, n_res = base["result"], noisy["result"]
        assert n_res["total"] == b_res["total"], \
            f"未知参数改变了总量: {b_res['total']} → {n_res['total']}"
        assert len(records_of(noisy)) == len(records_of(base)), "未知参数改变了返回条数"
        assert records_of(noisy)[0].get("goodsId") == records_of(base)[0].get("goodsId"), \
            "未知参数改变了排序结果（首条商品不一致）"


class TestHotWordsContract:
    def test_default_count_is_non_empty_and_unique(self, api):
        """不传 count 也要给出一组可用词：非空、全是字符串、不重复"""
        step("hot-words 默认参数")
        body = api.hot_words()
        assert is_ok(body), f"热搜词接口失败: {body.get('code')} {body.get('message')}"
        words = body.get("result") or []
        assert words, "热搜词为空，App 搜索页会没有可点的词"
        assert all(isinstance(w, str) and w.strip() for w in words), f"存在非字符串/空词: {words}"
        assert len(set(words)) == len(words), f"热搜词重复: {words}"

    @pytest.mark.xfail(reason="BUG-012 hot-words 的 count 参数被忽略：count=0 仍返回 5 条", strict=False)
    def test_count_param_is_honored(self, api):
        """count=0 语义上应返回空列表；实测写死 5 条，参数完全无效"""
        step("hot-words count=0")
        body = api.json("GET", "/goods/goods/hot-words", params={"count": 0})
        assert is_ok(body)
        assert (body.get("result") or []) == [], \
            f"count=0 仍返回 {len(body.get('result') or [])} 条，参数被忽略"


class TestCategoryIdValidation:
    @pytest.mark.parametrize("parent_id", INVALID_CATEGORY_IDS, ids=CATEGORY_IDS_DESC)
    def test_invalid_category_id_returns_empty_not_root(self, api, parent_id):
        """非法/不存在的分类 id：200 + 空数组，不 5xx、不退化成一级分类"""
        step(f"category get/{parent_id}")
        body = api.categories(parent_id)
        assert is_ok(body), f"非法分类 id 触发异常: {body.get('code')} {body.get('message')}"
        result = body.get("result")
        assert result == [] or result is None, \
            f"非法分类 id 返回了 {len(result or [])} 条数据（疑似退化成根分类）"
