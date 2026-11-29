# -*- coding: utf-8 -*-
"""交易域接口（购物车 / 结算，需 token；匿名统一 403）。"""
from __future__ import annotations

from api.base import ApiClient  # noqa: F401  （仅为类型提示可读性保留）


class TradeMixin:
    """购物车与结算相关方法"""

    def cart_list(self) -> dict:
        return self.json("GET", "/trade/carts/all")  # type: ignore[attr-defined]

    def cart_count(self) -> dict:
        return self.json("GET", "/trade/carts/count")  # type: ignore[attr-defined]

    def add_to_cart(self, sku_id: str, num: int = 1, cart_type: str = "CART") -> dict:
        return self.json("POST", "/trade/carts",  # type: ignore[attr-defined]
                         data={"skuId": sku_id, "num": num, "cartType": cart_type},
                         form=True)

    def update_cart_num(self, sku_id: str, num: int) -> dict:
        return self.json("POST", f"/trade/carts/sku/num/{sku_id}",  # type: ignore[attr-defined]
                         data={"num": num}, form=True)

    def update_cart_checked(self, sku_id: str, checked: bool) -> dict:
        return self.json("POST", f"/trade/carts/sku/checked/{sku_id}",  # type: ignore[attr-defined]
                         data={"checked": str(checked).lower()}, form=True)

    def remove_cart_item(self, sku_ids: str) -> dict:
        return self.json("DELETE", f"/trade/carts/sku/remove?skuIds={sku_ids}")  # type: ignore[attr-defined]

    def checkout_params(self, way: str = "CART") -> dict:
        """结算页参数（收货地址、可用优惠券、金额汇总）"""
        return self.json("GET", "/trade/carts/checked", params={"way": way})  # type: ignore[attr-defined]

    def create_trade(self, data: dict) -> dict:
        """创建交易（提交订单前一步），需登录 + 已勾选购物车"""
        return self.json("POST", "/trade/carts/create/trade", data=data)  # type: ignore[attr-defined]
