# -*- coding: utf-8 -*-
"""订单域接口（需 token）。"""
from __future__ import annotations

from typing import Optional


class OrderMixin:
    """订单列表 / 详情 / 取消"""

    def order_list(self, page: int = 1, size: int = 10, status: Optional[str] = None) -> dict:
        params = {"pageNumber": page, "pageSize": size}
        if status:
            params["status"] = status
        return self.json("GET", "/order/order", params=params)  # type: ignore[attr-defined]

    def order_detail(self, order_sn: str) -> dict:
        return self.json("GET", f"/order/order/{order_sn}")  # type: ignore[attr-defined]

    def cancel_order(self, order_sn: str, reason: dict) -> dict:
        return self.json("POST", f"/order/order/{order_sn}/cancel",  # type: ignore[attr-defined]
                         data=reason, form=True)
