# -*- coding: utf-8 -*-
"""接口契约测试：不看业务细节，只看「前后端约定」有没有被破坏。

这类用例的价值在于：后端换版本、加字段、改字段类型、改分页字段名，UI 层不一定立刻炸，
但会静默错乱；契约测试是这类回归的最早报警器。
"""
import math

import pytest

from api.lilishop_client import is_ok, records_of
from settings import Search
from utils.logger import step

pytestmark = pytest.mark.api

ENVELOPE_KEYS = {"code", "message", "result", "success", "timestamp"}


class TestResponseEnvelope:
    @pytest.mark.p1
    @pytest.mark.parametrize("name,path,params", [
        ("商品搜索", "/goods/goods/search", {"pageNumber": 1, "pageSize": 5}),
        ("热搜词", "/goods/goods/hot-words", {"count": 5}),
        ("一级分类", "/goods/category/get/0", None),
    ])
    def test_unified_envelope(self, api, name, path, params):
        """P1：所有公开接口必须是同一套响应壳，缺字段前端会直接读 undefined"""
        step(f"响应壳契约: {name}")
        body = api.json("GET", path, params=params)
        missing = ENVELOPE_KEYS - set(body)
        assert not missing, f"{name} 响应壳缺字段 {missing}，实际键 {list(body)}"
        assert body["success"] is True
        assert body["code"] == 200
        assert isinstance(body["timestamp"], int) and body["timestamp"] > 0, "timestamp 必须是毫秒数"

    @pytest.mark.p2
    def test_error_envelope_shape(self, api):
        """P2：异常响应也必须是同一套壳（含 code/message/success=false），不能裸抛 HTML"""
        step("错误响应壳契约")
        body = api.json("GET", "/goods/goods/search",
                        params={"pageNumber": 1, "pageSize": "abc"})
        assert body.get("success") is False
        assert isinstance(body.get("code"), int) and body["code"] != 200
        assert body.get("message"), "错误响应必须带可读 message"
        assert body.get("result") is None


class TestFieldContract:
    @pytest.mark.p1
    def test_goods_list_field_types(self, api):
        """P1：列表项字段类型契约——价格是数值、id 是字符串、缩略图是 http 链接"""
        step("列表字段类型")
        recs = records_of(api.search_goods(page=1, size=5))
        for r in recs:
            assert isinstance(r["goodsId"], str), "goodsId 必须为字符串（前端按字符串比对）"
            assert isinstance(r["id"], str), "id(skuId) 必须为字符串"
            assert isinstance(r["price"], (int, float)), f"price 类型异常: {type(r['price'])}"
            assert r["price"] >= 0
            assert isinstance(r["marketPrice"], (int, float))
            assert r["marketPrice"] >= 0
            assert str(r["thumbnail"]).startswith("http"), "缩略图必须是可访问 URL"
            assert str(r["storeId"]).strip() != "", "storeId 为空，前端店铺跳转会断"

    @pytest.mark.p2
    def test_price_not_above_market_price_inconsistency(self, api):
        """P2：售价明显高于市场价的商品会被用户投诉，这里做一次抽样体检（发现脏数据即记录）"""
        step("价格合理性抽样")
        recs = records_of(api.search_goods(page=1, size=20))
        abnormal = [r for r in recs
                    if float(r["price"]) > float(r["marketPrice"] or 0) * 10
                    and float(r["marketPrice"] or 0) > 0]
        # 演示环境存在 marketPrice=1.0 的测试数据，这里只报警不判失败，避免误伤
        if abnormal:
            print(f"[数据体检] 售价远高于市场价的商品 {len(abnormal)} 条: "
                  f"{[r['goodsName'] for r in abnormal[:3]]}")


class TestPaginationContract:
    @pytest.mark.p1
    def test_pagination_math(self, api):
        """P1：分页字段自洽——pages 必须等于 ceil(total/size)，且 total ≥ 本页条数"""
        step("分页数学一致性")
        body = api.search_goods(page=1, size=Search.PAGE_SIZE)
        r = body["result"]
        total, size, pages = r["total"], r["size"], r["pages"]
        assert size == Search.PAGE_SIZE
        assert len(r["records"]) <= size
        assert total >= len(r["records"]), "total 小于本页条数，统计口径错误"
        assert pages == math.ceil(total / size), f"pages={pages} 与 ceil({total}/{size}) 不一致"

    @pytest.mark.p2
    def test_out_of_range_page(self, api):
        """P2：超出末页的请求应返回空列表，而不是报错或回第一页数据"""
        step("超出末页")
        first = api.search_goods(page=1, size=50)["result"]
        last_page = first["pages"] + 5
        body = api.search_goods(page=last_page, size=50)
        assert is_ok(body), f"越界页码不应返回业务错误: {body.get('message')}"
        assert records_of(body) == [], "越界页码返回了数据，分页逻辑有误"


class TestCategoryContract:
    @pytest.mark.p1
    def test_top_categories(self, api):
        """P1：一级分类——数量、层级、父子关系必须成立（分类页 UI 直接依赖）"""
        step("一级分类")
        body = api.categories(0)
        assert is_ok(body)
        cats = body["result"]
        assert isinstance(cats, list) and len(cats) >= 5, f"一级分类数量异常: {len(cats)}"
        for c in cats:
            assert c.get("name"), "分类名为空"
            assert str(c.get("parentId")) == "0", f"一级分类 parentId 应为 0，实际 {c.get('parentId')}"
            assert c.get("level") == 0
