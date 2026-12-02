# -*- coding: utf-8 -*-
"""接口层：商品域主流程。

设计说明（资深测试视角）：
  - 断言分三层：HTTP/业务码 → 结构契约 → 业务语义（数据不能自相矛盾）
  - 不把「演示环境的数据」写死：商品 id、total 会变，只断言取值范围与自洽性
"""
import pytest

from api.lilishop_client import code_of, is_ok, records_of
from settings import Search
from utils.logger import step


pytestmark = pytest.mark.api


@pytest.fixture(scope="module")
def sample(api):
    """取一条稳定的样例商品，后续详情类用例复用，减少对搜索的重复依赖"""
    body = api.search_goods(page=1, size=Search.PAGE_SIZE)
    assert is_ok(body), f"搜索接口不可用: {body}"
    recs = records_of(body)
    assert recs, "搜索结果为空，后续用例无法构造数据"
    first = recs[0]
    return {
        "goodsId": str(first.get("goodsId") or first.get("id")),
        "skuId": str(first.get("id")),
        "goodsName": first.get("goodsName"),
        "price": first.get("price"),
    }


class TestGoodsSearch:
    @pytest.mark.smoke
    def test_search_default_returns_page(self, api):
        """P0：默认搜索返回分页结构，字段齐全"""
        step("GET /goods/goods/search 默认分页")
        body = api.search_goods(page=1, size=Search.PAGE_SIZE)
        assert is_ok(body), f"业务码非 200: {body.get('code')} {body.get('message')}"
        assert body.get("success") is True

        result = body["result"]
        assert isinstance(result.get("records"), list), "缺少 result.records"
        assert len(result["records"]) == Search.PAGE_SIZE, "pageSize 未生效"
        assert result.get("total", 0) > 0, "商品总数异常"
        assert result.get("size") == Search.PAGE_SIZE
        assert result.get("current") == 1

        required = {"goodsId", "id", "goodsName", "price", "storeId", "thumbnail"}
        first = result["records"][0]
        missing = required - set(first)
        assert not missing, f"列表项缺字段: {missing}"

    @pytest.mark.p1
    def test_search_with_keyword(self, api):
        """P1：关键词搜索必须返回结果，且首批结果与关键词相关"""
        step(f"关键词搜索: {Search.KEYWORD}")
        body = api.search_goods(keyword=Search.KEYWORD, page=1, size=Search.PAGE_SIZE)
        assert is_ok(body)
        recs = records_of(body)
        assert recs, f"关键词「{Search.KEYWORD}」搜不到商品（数据/索引问题）"

        # ES 分词会带来弱相关结果，这里只做「至少命中一条」的软断言，避免误报
        names = [r.get("goodsName") or "" for r in recs]
        assert any(Search.KEYWORD in n for n in names), f"结果与关键词无明显相关性: {names}"

    @pytest.mark.p1
    @pytest.mark.xfail(reason="BUG-001 已知缺陷：搜索分页无稳定排序，同分商品跨页漂移导致重复",
                       strict=False)
    def test_pagination_no_duplicate(self, api):
        """P1：翻页不重复——同一商品不应同时出现在第 1、2 页。

        实测已复现：goodsId 2122265813135362 同时出现在第 1、2 页。
        根因是 ES 检索结果默认按 _score 排序，分数相同且未追加稳定排序键时，分页游标会漂移。
        修复建议：排序条件追加 goodsId desc 兜底（searchSourceBuilder.sort("goodsId", ASC)）。
        """
        step("翻页去重校验")
        p1 = records_of(api.search_goods(page=1, size=10))
        p2 = records_of(api.search_goods(page=2, size=10))
        assert p1 and p2, "分页数据不足两页"
        ids1 = {str(r.get("goodsId")) for r in p1}
        ids2 = {str(r.get("goodsId")) for r in p2}
        assert ids1.isdisjoint(ids2), f"分页重复: {ids1 & ids2}"

    @pytest.mark.p2
    def test_search_empty_keyword_result(self, api):
        """P2：搜不到的词应返回空列表而不是报错或全量数据"""
        step("无结果关键词")
        body = api.search_goods(keyword="zzzz_not_exist_goods_9x7", page=1, size=5)
        assert is_ok(body)
        assert records_of(body) == [] or body["result"].get("total") == 0


class TestGoodsDetail:
    @pytest.mark.smoke
    def test_goods_info_fields(self, api, sample):
        """P0：商品基础信息——名称、上下架状态、类目路径必须完整"""
        step(f"GET /goods/goods/get/{sample['goodsId']}")
        body = api.goods_info(sample["goodsId"])
        assert is_ok(body), f"商品详情失败: {body}"
        r = body["result"]
        assert r.get("id") == sample["goodsId"]
        assert r.get("goodsName"), "商品名称为空"
        assert r.get("marketEnable") in ("UPPER", "DOWN"), f"上下架状态非法: {r.get('marketEnable')}"
        assert r.get("categoryPath"), "类目路径为空"
        assert r.get("goodsGalleryList"), "商品图集为空"

    @pytest.mark.smoke
    def test_goods_sku_stock(self, api, sample):
        """P0：规格库存——请求的 skuId 必须能在返回的规格里找到，数量非负"""
        step(f"GET /goods/goods/sku/{sample['goodsId']}/{sample['skuId']}")
        body = api.goods_sku(sample["goodsId"], sample["skuId"])
        assert is_ok(body), f"规格接口失败: {body}"
        result = body["result"]
        assert isinstance(result.get("data"), dict), "缺少商品主体 result.data"
        assert isinstance(result.get("specs"), list) and result["specs"], "缺少规格列表 result.specs"

        sku_ids = {str(s.get("skuId")) for s in result["specs"]}
        assert sample["skuId"] in sku_ids, f"请求 sku 不在规格列表: {sku_ids}"

        for s in result["specs"]:
            assert s.get("quantity", -1) >= 0, "库存为负数（脏数据）"

    @pytest.mark.p1
    def test_hot_words(self, api):
        """P1：热搜词接口——数量可控、内容非空"""
        step("GET /goods/goods/hot-words")
        body = api.hot_words(count=5)
        assert is_ok(body)
        words = body["result"]
        assert isinstance(words, list) and words, "热搜词为空"
        assert len(words) <= 5, f"count 参数未生效，返回 {len(words)} 条"
        assert all(isinstance(w, str) and w.strip() for w in words)


class TestCrossInterface:
    @pytest.mark.p1
    def test_search_detail_consistency(self, api, sample):
        """P1：跨接口一致性——列表与详情必须按 skuId 对齐，名称与价格不能变样。

        口径修正（2026-12-02 检测）：
            原断言写的是「列表 goodsName == 详情 goodsName」，实测会误报。
            原因：搜索列表是 **SKU 维度**逐行返回的（同一 goodsId 出现多行，
            goodsName 分别是「华为 1」「华为 2」），而详情返回的是 **SPU 维度**的
            goodsName（「华为」）。两者本来就不该相等，正确的对齐键是 skuId。
        """
        step("搜索 ↔ 详情 一致（按 skuId 对齐）")
        detail = api.goods_info(sample["goodsId"])["result"]
        assert detail.get("goodsName"), "详情 SPU 名称为空"

        skus = detail.get("skuList") or []
        matched = next((s for s in skus if str(s.get("id")) == sample["skuId"]), None)
        assert matched, f"列表 skuId={sample['skuId']} 不在详情的 skuList 中"

        # 同一 SKU 的名称与价格必须一致（列表按 SKU 展示，详情规格面板也按 SKU 展示）
        assert matched.get("goodsName") == sample["goodsName"], \
            f"同一 SKU 名称分叉: 列表 {sample['goodsName']!r} vs 详情 {matched.get('goodsName')!r}"
        assert abs(float(matched.get("price") or 0) - float(sample["price"])) < 1e-6, \
            f"同一 SKU 价格分叉: 列表 {sample['price']} vs 详情 {matched.get('price')}"
        assert float(detail.get("price") or 0) >= 0
