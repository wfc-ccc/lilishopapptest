# -*- coding: utf-8 -*-
"""接口层：跨接口数据完整性与静态资源可用性。

为什么单独一份：
    这些断言不关心「单个接口有没有返回 200」，而关心两件事——
    ① 两个接口说的是不是同一件事（同一 SKU 的价格/库存/归属是否一致）；
    ② 接口交给前端的资源是不是真的能用（图片能不能打开）。
    它们最容易被「重构时顺手改了字段」静默破坏：业务用例全绿，App 却显示错价、灰图。

实测基线（演示环境 2026-12-02）：
    - 详情价 = 该 SPU 最低 SKU 价（8/8 商品成立），是「¥起」的取数口径
    - 在售（UPPER）商品至少有一个 SKU 有库存（8/8 成立）
    - 缩略图与图集 10/10 可访问，Content-Type 均为 image/*
    - SKU 接口不校验 goodsId 与 skuId 归属，可返回别的商品的 SKU → BUG-010
"""
import pytest
import requests

from api.lilishop_client import is_ok, records_of
from utils.logger import step

pytestmark = pytest.mark.api


@pytest.fixture(scope="module")
def samples(api):
    """取 3 个「不同 goodsId」的样例：搜索列表按 SKU 逐行返回，必须去重到 SPU

    不去重的话三条样例会全部指向同一个商品，「跨接口一致性」就退化成单商品自证。
    """
    recs = records_of(api.search_goods(page=1, size=8))
    assert recs, "搜索结果为空，无法构造样例"
    seen, picked = set(), []
    for rec in recs:
        gid = str(rec["goodsId"])
        if gid in seen:
            continue
        seen.add(gid)
        picked.append({
            "goodsId": gid,
            "skuId": str(rec["id"]),
            "goodsName": rec.get("goodsName") or "",
            "price": float(rec.get("price") or 0),
            "thumbnail": str(rec.get("thumbnail") or ""),
        })
        if len(picked) == 3:
            break
    assert len(picked) >= 2, f"去重后样例不足 2 个（{len(picked)}），搜索列表可能只返回一个 SPU"
    return picked


class TestSkuOwnership:
    @pytest.mark.p1
    @pytest.mark.xfail(
        reason="BUG-010 SKU 接口不校验 goodsId 与 skuId 的归属关系，可返回其他商品的 SKU",
        strict=False)
    def test_sku_must_belong_to_goods(self, api, samples):
        """SKU 接口必须校验「这个 skuId 是否属于这个 goodsId」。

        实测：用商品 A 的 goodsId 配商品 B 的 skuId 请求，返回 200，
        result.data 直接是 B 的 SKU（id 与 goodsName 都属于 B），goodsId 参数被完全忽略。
        风险：前端只要传入被篡改的 skuId，就能在 A 的详情页里展示 B 的价格与库存，
        加购也会落到 B 上——属于身份校验缺失（越权读取他人商品数据），
        而不是简单的「多返回一个字段」。
        """
        step(f"SKU 归属校验: goods={samples[0]['goodsId']} sku={samples[1]['skuId']}")
        body = api.goods_sku(samples[0]["goodsId"], samples[1]["skuId"])
        assert not is_ok(body), \
            f"混搭 goodsId/skuId 竟然成功：返回了 {((body.get('result') or {}).get('data') or {}).get('id')}"

    @pytest.mark.p1
    def test_sku_endpoint_matches_selected_sku(self, api, samples):
        """正常配对时，SKU 接口的 data.id 必须是请求的 skuId（不能被 SPU 默认规格顶替）。

        这是上面那条 xfail 的「正向护栏」：归属校验缺失时容易被顺手改成
        「返回该 SPU 第一个 SKU」，那种修复会让详情页永远显示默认规格的价格。
        """
        step(f"SKU 接口自证: {samples[0]['goodsId']}")
        body = api.goods_sku(samples[0]["goodsId"], samples[0]["skuId"])
        assert is_ok(body), f"SKU 接口失败: {body}"
        data = (body.get("result") or {}).get("data") or {}
        assert str(data.get("id")) == samples[0]["skuId"], \
            f"SKU 接口返回了别的规格: {data.get('id')} != {samples[0]['skuId']}"


class TestDetailData:
    @pytest.mark.p1
    def test_detail_price_equals_lowest_sku_price(self, api, samples):
        """详情页顶部售价必须等于该 SPU 的最低 SKU 价（详情页「¥111 起」的取数口径）。

        分叉后果：列表/详情显示 111 元起，点开规格变成 120 元，
        用户认为是「标价套路」，也容易被投诉为虚假价格展示。
        """
        step("详情价 vs SKU 最低价")
        for s in samples:
            detail = api.goods_info(s["goodsId"]).get("result") or {}
            skus = detail.get("skuList") or []
            assert skus, f"{s['goodsName'][:12]} 详情缺少 skuList，无法渲染规格面板"
            prices = [float(x.get("price") or 0) for x in skus]
            assert float(detail.get("price") or 0) == min(prices), \
                f"{s['goodsName'][:12]} 详情价 {detail.get('price')} != 最低 SKU 价 {min(prices)}"

    @pytest.mark.p1
    def test_listed_goods_has_stock(self, api, samples):
        """在售（UPPER）商品至少要有一个 SKU 有库存。

        库存为 0 时前端会把所有规格置灰，「加入购物车」按钮点不动；
        但接口仍返回 200，列表页也照常展示——用户点进去才发现买不了。
        """
        step("在售商品可购买性")
        checked = 0
        for s in samples:
            detail = api.goods_info(s["goodsId"]).get("result") or {}
            if detail.get("marketEnable") != "UPPER":
                continue  # 下架商品不要求库存
            checked += 1
            skus = detail.get("skuList") or []
            assert skus, f"{s['goodsName'][:12]} 在售却没有 skuList"
            stock = sum(int(x.get("quantity") or 0) for x in skus)
            assert stock > 0, f"{s['goodsName'][:12]} 在售但全部规格库存为 0，前端会置灰加购按钮"
        assert checked >= 1, "样例里没有在售商品，无法验证（演示环境数据异常）"

    @pytest.mark.p2
    def test_params_fields_complete(self, api, samples):
        """商品参数项必须是 {paramName, paramValue} 齐全的键值对。

        缺 value 会让详情页渲染成「屏幕尺寸：」这种空行，比不展示更难看。
        允许商品没有任何参数（实测「罗汉果」就是 0 条），但只要有，就必须完整。
        """
        step("商品参数完整性")
        gaps = []
        for s in samples:
            detail = api.goods_info(s["goodsId"]).get("result") or {}
            for item in detail.get("goodsParamsDTOList") or []:
                if not item.get("paramName") or not item.get("paramValue"):
                    gaps.append((s["goodsName"][:10], item))
        assert not gaps, f"参数项缺字段: {gaps[:3]}"


class TestStaticAssets:
    @pytest.mark.p2
    def test_thumbnail_and_gallery_are_reachable(self, api, samples):
        """商品图必须真的能打开：缩略图 + 图集抽样请求，必须 200 且 Content-Type 是 image/*。

        为什么值得写：图片 404 不会让任何业务用例失败，但首页会出现大片灰块，
        属于「接口全绿、体验全崩」的典型。这里用 GET 而不是 HEAD——
        演示环境走的是 OSS，部分 CDN 对 HEAD 返回 403，误报率反而更高。
        """
        step("商品图片可用性")
        urls = [s["thumbnail"] for s in samples if s["thumbnail"]]
        detail = api.goods_info(samples[0]["goodsId"]).get("result") or {}
        urls += [str(u) for u in (detail.get("goodsGalleryList") or [])[:2]]
        assert len(urls) >= 2, f"样例里没有图片地址，无法验证: {urls}"

        failed = []
        for url in urls:
            assert url.startswith("http"), f"图片地址不是 http(s): {url!r}"
            try:
                resp = requests.get(url, timeout=8, stream=True)
            except requests.RequestException as e:
                failed.append((url, type(e).__name__))
                continue
            kind = resp.headers.get("content-type", "")
            if resp.status_code != 200 or not kind.startswith("image/"):
                failed.append((url, resp.status_code, kind))
            resp.close()
        assert not failed, f"图片不可用 {len(failed)}/{len(urls)}: {failed[:3]}"


class TestListDataQuality:
    @pytest.mark.p2
    def test_sales_metrics_not_negative(self, api):
        """销量与评论数不得为负：负数会直接渲染成「已售 -3」，是肉眼可见的脏数据。

        抽样 20 条而不是翻全量，避免为了「统计口径完整」把 40 秒的接口回归拖成几分钟。
        实测 30 条内无负值，字段缺失（commentNum=None）属正常，不计入失败。
        """
        step("列表销量数据体检")
        recs = records_of(api.search_goods(page=1, size=20))
        assert recs, "搜索无结果，无法做数据体检"
        bad = [(r.get("goodsName", "")[:12], r.get("buyCount"), r.get("commentNum"))
               for r in recs
               if (r.get("buyCount") or 0) < 0 or (r.get("commentNum") or 0) < 0]
        assert not bad, f"销量/评论数为负: {bad[:3]}"
