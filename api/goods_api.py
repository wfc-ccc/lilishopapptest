# -*- coding: utf-8 -*-
"""商品域接口（公开，无需 token）。

分层约定：
    本文件只负责「拼路径 + 传参 + 返 body」，不写断言；
    字段契约、跨接口一致性留给 testcases/test_api_*.py。
实测（演示环境）：
    - /goods/goods/search 返回 result.{current,size,total,pages,records}
    - /goods/goods/get/{id} 用 `skuList` 承载规格，字段里**没有** goodsId / stock
    - /goods/goods/sku/{goodsId}/{skuId} 返回 specs / data / promotionMap
    - /goods/goods/search/related 返回的是**筛选面板聚合**（brands/categories/paramOptions），
      名字叫 related 但不是"相关商品"，命名与语义不符（见缺陷清单观察项）
"""
from __future__ import annotations

from typing import Optional

from api.base import ApiClient


class GoodsMixin:
    """商品域方法集合（Mixin，本身不含 transport，由 LilishopClient 组合）"""

    def search_goods(self, keyword: Optional[str] = None, page: int = 1,
                     size: int = 10, sort: Optional[str] = None,
                     category_id: Optional[str] = None) -> dict:
        """商品搜索，对应 /goods/goods/search

        :param category_id: 分类筛选（实测生效：全量 total=24081，按一级分类降到 6404）
        """
        params = {"pageNumber": page, "pageSize": size}
        if keyword:
            params["keyword"] = keyword
        if sort:
            params["sort"] = sort
        if category_id:
            params["categoryId"] = category_id
        return self.json("GET", "/goods/goods/search", params=params)  # type: ignore[attr-defined]

    def search_filters(self, goods_id: str, size: int = 3) -> dict:
        """筛选面板聚合数据（品牌/分类/参数），对应 /goods/goods/search/related"""
        return self.json("GET", "/goods/goods/search/related",  # type: ignore[attr-defined]
                         params={"goodsId": goods_id, "pageSize": size})

    def related_goods(self, goods_id: str, size: int = 3) -> dict:
        """历史命名保留：该接口实际返回筛选聚合而不是相关商品，新用例请用 search_filters"""
        return self.search_filters(goods_id, size)

    def hot_words(self, count: int = 5) -> dict:
        """热搜词，result 是字符串数组"""
        return self.json("GET", "/goods/goods/hot-words", params={"count": count})  # type: ignore[attr-defined]

    def goods_sku(self, goods_id: str, sku_id: str) -> dict:
        """商品详情 + 规格库存，对应 /goods/goods/sku/{goodsId}/{skuId}"""
        return self.json("GET", f"/goods/goods/sku/{goods_id}/{sku_id}")  # type: ignore[attr-defined]

    def goods_info(self, goods_id: str) -> dict:
        """商品详情（含 skuList），对应 /goods/goods/get/{goodsId}"""
        return self.json("GET", f"/goods/goods/get/{goods_id}")  # type: ignore[attr-defined]

    # 语义化别名：新代码用 goods_detail，旧用例的 goods_info 继续可用
    goods_detail = goods_info

    def categories(self, parent_id: int = 0) -> dict:
        """分类树：parent_id=0 返回一级（每个节点内嵌 children），传 id 返回其子级列表"""
        return self.json("GET", f"/goods/category/get/{parent_id}")  # type: ignore[attr-defined]

    def category_children(self, parent_id: str) -> dict:
        """取某分类下的子级（实测每个子节点 parentId 等于入参）"""
        return self.categories(parent_id)  # type: ignore[arg-type]
