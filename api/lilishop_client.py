# -*- coding: utf-8 -*-
"""接口层兼容门面：对外仍暴露 LilishopClient 与断言辅助。

为什么保留这个文件：
    6 个历史接口用例、conftest 的 api fixture 都 `from api.lilishop_client import ...`，
    内部拆成 base + 四个域模块后，只要这里组合一下就能零改动兼容。
    新代码想按域引用也可以直接 `from api.goods_api import GoodsMixin`。

组合方式：
    LilishopClient = 四个域 Mixin + ApiClient（transport）
    这样 `api.search_goods()` / `api.cart_list()` / `api.sms_login()` 依旧都在同一个对象上，
    用例不需要关心某个方法属于哪个域。
"""
from __future__ import annotations

from api.base import (  # noqa: F401  re-export，历史 import 路径保持不变
    SUCCESS_CODE,
    ApiClient,
    code_of,
    is_ok,
    records_of,
)
from api.goods_api import GoodsMixin
from api.member_api import MemberMixin
from api.order_api import OrderMixin
from api.trade_api import TradeMixin


class LilishopClient(GoodsMixin, TradeMixin, OrderMixin, MemberMixin, ApiClient):
    """一个客户端打通四个域；基类顺序保证 ApiClient 的 __init__ 生效"""

    def __repr__(self) -> str:
        return f"<LilishopClient {self.base_url} token={'yes' if self.token else 'no'}>"


__all__ = ["LilishopClient", "ApiClient", "SUCCESS_CODE", "code_of", "is_ok", "records_of"]
