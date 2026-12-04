# -*- coding: utf-8 -*-
"""可售商品采样：给「详情 / SKU / 库存」类用例构造稳定的测试数据。

为什么需要这一层：
    搜索列表不按上下架状态过滤。实测 2026-12-03：列表首条「华为」在 10:40 被编辑后
    进入待审核（authFlag=TOBEAUDITED），详情接口仍是 marketEnable=UPPER，但
    /goods/goods/sku 直接返回 11001「商品已下架」——四个详情/SKU 用例集体红在数据上，
    而不是功能上。与其在每个 fixture 里复制一遍筛选逻辑，不如统一收口到这里。

「可售」的判定（全部满足）：
    ① 详情接口 200
    ② marketEnable=UPPER（在售）
    ③ authFlag=PASS（审核通过；待审核商品 SKU 接口会拒绝）
    ④ 列表项的 skuId 确实在详情 skuList 里，且该 SKU 库存 > 0
    ⑤ SKU 接口对本 sku 返回成功（最终以接口实际可用为准，防止漏掉新的状态字段）

返回字段：
    goodsId / skuId / goodsName（列表口径，便于做跨接口比对）/ price / thumbnail
"""
from __future__ import annotations

from typing import List, Optional

from api.lilishop_client import is_ok, records_of


def sellable_goods(api, count: int = 3, scan: int = 12,
                   keyword: Optional[str] = None) -> List[dict]:
    """从搜索结果里挑出 count 个「可售」商品（去重到 SPU 维度）

    :param api: 匿名 LilishopClient（只调用公开接口）
    :param count: 需要几个不同 goodsId 的样例
    :param scan: 最多检查列表前多少条（列表会有同一 SPU 的多个 SKU，需要留余量）
    :param keyword: 可选关键词，默认用首页推荐列表
    """
    body = api.search_goods(keyword=keyword, page=1, size=scan)
    assert is_ok(body), f"搜索接口不可用: {body.get('code')} {body.get('message')}"
    recs = records_of(body)
    assert recs, "搜索结果为空，无法构造样例商品"

    picked: List[dict] = []
    seen = set()
    for rec in recs:
        goods_id = str(rec.get("goodsId") or "")
        sku_id = str(rec.get("id") or "")
        if not goods_id or not sku_id or goods_id in seen:
            continue
        seen.add(goods_id)

        info = api.goods_info(goods_id)
        if not is_ok(info):
            continue
        detail = info.get("result") or {}
        if detail.get("marketEnable") != "UPPER":
            continue
        if detail.get("authFlag") not in (None, "PASS"):
            continue

        skus = detail.get("skuList") or []
        match = next((s for s in skus if str(s.get("id")) == sku_id), None)
        if match is None or int(match.get("quantity") or 0) <= 0:
            continue

        # 最终以接口实际可用为准：详情能看 ≠ 规格能选（待审核商品就卡在这一步）
        if not is_ok(api.goods_sku(goods_id, sku_id)):
            continue

        picked.append({
            "goodsId": goods_id,
            "skuId": sku_id,
            "goodsName": rec.get("goodsName") or match.get("goodsName") or "",
            "price": float(match.get("price") or rec.get("price") or 0),
            "thumbnail": str(rec.get("thumbnail") or detail.get("thumbnail") or ""),
        })
        if len(picked) >= count:
            break

    return picked
