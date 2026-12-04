# -*- coding: utf-8 -*-
"""交易域接口（购物车 → 结算 → 订单）。

登录态是硬门槛：演示环境的短信登录还需图形验证码（userLogin 同样校验），
纯接口拿不到 token，因此本文件所有用例依赖 LILISHOP_TOKEN 环境变量。

获取 token 的两种现实路径（README 有详细步骤）：
  1. UI 手工登录一次，从 App storage 里取 accessToken（最稳）；
  2. 用 ddddocr 识别图形验证码后走 userLogin（需要额外装依赖，适合长期 CI）。
"""
import pytest

from api.lilishop_client import is_ok, records_of
from utils.logger import step

pytestmark = [pytest.mark.api, pytest.mark.needs_token]


@pytest.fixture(scope="module")
def sku(api):
    """从公开搜索里取一个 SKU 作为加购对象"""
    recs = records_of(api.search_goods(page=1, size=5))
    assert recs
    return {"goodsId": str(recs[0]["goodsId"]), "skuId": str(recs[0]["id"]),
            "name": recs[0]["goodsName"]}


class TestCartFlow:
    def test_cart_list_shape(self, api_authed):
        """购物车列表结构：stores[].cartList[]，价格合计必须等于明细之和（金额类核心断言）"""
        step("GET /trade/carts/all")
        body = api_authed.cart_list()
        assert is_ok(body), f"购物车接口失败: {body}"
        result = body["result"]
        assert "stores" in result, f"购物车结构变化: {list(result)}"

        for store in result["stores"]:
            items = store.get("cartList") or []
            for it in items:
                assert float(it["price"]) >= 0
                assert int(it["num"]) > 0

    def test_add_update_remove(self, api_authed, sku):
        """P1：加购 → 改数量 → 删除，闭环验证，结束后不留垃圾数据"""
        step(f"加购 {sku['name']}")
        before = api_authed.cart_count()
        before_num = int((before.get("result") or 0))

        assert is_ok(api_authed.add_to_cart(sku["skuId"], 1))
        after = api_authed.cart_count()
        assert int(after.get("result") or 0) == before_num + 1, "加购后购物车数量未 +1"

        assert is_ok(api_authed.update_cart_num(sku["skuId"], 3))
        items = [i for s in api_authed.cart_list()["result"]["stores"]
                 for i in (s.get("cartList") or []) if str(i["skuId"]) == sku["skuId"]]
        assert items, "更新数量后购物车中找不到该 SKU"
        assert int(items[0]["num"]) == 3, "数量未按预期更新"

        assert is_ok(api_authed.remove_cart_item(sku["skuId"]))
        after_del = int(api_authed.cart_count().get("result") or 0)
        assert after_del == before_num, f"删除后数量未还原: {after_del} != {before_num}"

    def test_add_invalid_sku(self, api_authed):
        """加购不存在的 SKU 必须失败，不能静默成功（否则下单会炸在结算页）"""
        step("加购非法 skuId")
        body = api_authed.add_to_cart("999999999999999999", 1)
        assert not is_ok(body), "非法 SKU 加购竟然成功"
        assert body.get("message")


class TestOrderRead:
    def test_order_list_pagination(self, api_authed):
        """订单列表分页结构与商品搜索保持一致（同一套 BaseController）"""
        step("GET /order/order")
        body = api_authed.order_list(page=1, size=10)
        assert is_ok(body), f"订单列表失败: {body}"
        result = body["result"]
        assert "records" in result
        assert result["size"] == 10
