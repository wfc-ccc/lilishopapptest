# -*- coding: utf-8 -*-
"""接口层：商品目录域（分类树 / 筛选聚合 / SKU 一致性 / 热搜词）。

为什么单独一个文件：
    原 test_api_goods.py 覆盖的是「搜索列表 + 单个商品详情」；
    而分类树的层级关系、筛选面板的数据结构、详情与 SKU 接口的一致性，
    恰恰是 App 分类页和详情页 SKU 面板的数据来源，此前没有用例守护。

断言口径：
    不写死分类数、商品数、品牌数（演示环境每天都在变），只断言
    ① 结构完整 ② 层级/父引用自洽 ③ 筛选必须收敛 ④ 跨接口同源字段一致。
"""
import pytest

from api.lilishop_client import is_ok, records_of
from utils.logger import step

pytestmark = pytest.mark.api


@pytest.fixture(scope="module")
def sample(api):
    """取一条样例商品：搜索第 1 条（列表项同时带 goodsId 与 skuId）"""
    body = api.search_goods(page=1, size=3)
    assert is_ok(body), f"搜索接口不可用: {body}"
    recs = records_of(body)
    assert recs, "搜索结果为空，目录域用例无法构造数据"
    first = recs[0]
    return {
        "goodsId": str(first.get("goodsId")),
        "skuId": str(first.get("id")),
        "price": first.get("price"),
    }


@pytest.fixture(scope="module")
def root_categories(api):
    """一级分类（每个节点内嵌 children，二级/三级在同一棵树里）"""
    body = api.categories(0)
    assert is_ok(body), f"分类树接口不可用: {body}"
    cats = body.get("result") or []
    assert isinstance(cats, list) and cats, "一级分类为空"
    return cats


class TestCategoryTree:
    def test_root_structure(self, root_categories):
        """P1：一级分类字段齐全，且多数节点带子级（空树会让分类页直接白屏）

        刻意不断言「一级 level == 1」：
            /goods/category/get/0 里既有 level=0 的节点（数码办公），
            也有 level=1 的节点（手机通讯，历史数据遗留），基址不统一。
            写死数值第二天就红，这里只校验父子 level 递增（见下一条）。
        """
        step("GET /goods/category/get/0 结构校验")
        for node in root_categories:
            assert node.get("id"), f"分类缺 id: {node}"
            assert node.get("name"), f"分类缺 name: {node}"
            assert isinstance(node.get("level"), int), f"分类 level 非整数: {node.get('name')} -> {node.get('level')}"
            assert node.get("level") in (0, 1), \
                f"一级分类 level 超出预期（0/1）: {node.get('name')} -> {node.get('level')}"
        with_children = [n for n in root_categories if n.get("children")]
        assert len(with_children) >= max(2, len(root_categories) // 2), \
            f"带子级的分类过少（{len(with_children)}/{len(root_categories)}），分类页可能无法下钻"

    @pytest.mark.parametrize("index", [0, 1])
    def test_children_belong_to_parent(self, api, root_categories, index):
        """P1：按父 id 取子级，返回的每个节点 parentId 必须指向该父级

        这是分类页「下钻」的核心契约：父子引用错了，前端会渲染出别家的子分类。
        实测 /goods/category/get/{id} 返回的是子级列表（而不是该节点本身）。
        """
        index = min(index, len(root_categories) - 1)
        parent = root_categories[index]
        step(f"下钻分类: {parent['name']}")
        body = api.category_children(parent["id"])
        assert is_ok(body), f"子分类接口不可用: {body}"
        children = body.get("result") or []
        assert children, f"分类「{parent['name']}」没有子级，下钻链路中断"
        for child in children:
            assert str(child.get("parentId")) == str(parent["id"]), \
                f"子分类父引用错误: {child.get('name')} parentId={child.get('parentId')} 期望 {parent['id']}"
            assert child.get("level") == parent.get("level", 0) + 1, \
                f"子分类 level 不连续: {child.get('name')} -> {child.get('level')}"

    def test_tree_ids_unique(self, root_categories):
        """P2：同一棵树内分类 id 不得重复（重复会让「选中态」串到两个节点）"""
        ids = []
        for node in root_categories:
            ids.append(str(node["id"]))
            for child in node.get("children") or []:
                ids.append(str(child["id"]))
                for leaf in child.get("children") or []:
                    ids.append(str(leaf["id"]))
        dup = {i for i in ids if ids.count(i) > 1}
        assert not dup, f"分类树存在重复 id（同一节点被挂在多个父级下）: {dup}"
        assert len(ids) >= 5, f"分类树节点过少（{len(ids)}），疑似只返回了一级"

    def test_category_filter_narrows_result(self, api, root_categories, sample):
        """P1：分类筛选必须收敛——按分类过滤后的 total 不能大于全量 total

        这是一个很容易被忽略的契约：筛选条件传错（比如把 categoryId 当关键字），
        接口往往仍返回 200，但结果集等价于全量，用户看到的就是"筛选没生效"。
        """
        step("分类筛选收敛性校验")
        full = api.search_goods(page=1, size=1)
        assert is_ok(full)
        full_total = (full.get("result") or {}).get("total") or 0

        target = root_categories[0]
        filtered = api.search_goods(page=1, size=1, category_id=target["id"])
        assert is_ok(filtered), f"分类筛选请求失败: {filtered}"
        filtered_total = (filtered.get("result") or {}).get("total") or 0
        assert filtered_total <= full_total, \
            f"分类筛选没有收敛：筛选 {filtered_total} > 全量 {full_total}（参数可能未生效）"
        assert filtered_total > 0, f"分类「{target['name']}」下没有任何商品，分类页会空列表"


class TestFilterAggregation:
    def test_three_blocks_present(self, api, sample):
        """P1：筛选面板三块数据（品牌/分类/规格参数）齐全，且每项都有 name+value"""
        step("GET /goods/goods/search/related 筛选聚合")
        body = api.search_filters(sample["goodsId"])
        assert is_ok(body), f"筛选聚合接口不可用: {body}"
        result = body.get("result") or {}
        for block in ("brands", "categories", "paramOptions"):
            assert isinstance(result.get(block), list) and result[block], \
                f"筛选块 {block} 缺失或为空，前端筛选面板会出现空白分区"
        for item in result["brands"][:10]:
            assert item.get("name") and item.get("value"), f"品牌项字段不全: {item}"

    def test_brand_values_unique(self, api, sample):
        """P2：品牌 value 不得重复（重复会出现两个同名筛选项，点了结果还不一样）"""
        result = api.search_filters(sample["goodsId"]).get("result") or {}
        values = [str(b.get("value")) for b in result.get("brands") or []]
        dup = {v for v in values if values.count(v) > 1}
        assert not dup, f"品牌 value 重复: {list(dup)[:5]}"

    def test_param_options_shape(self, api, sample):
        """P2：规格参数项契约为 {key, values[]}，values 必须是字符串数组"""
        result = api.search_filters(sample["goodsId"]).get("result") or {}
        options = result.get("paramOptions") or []
        for opt in options[:10]:
            assert opt.get("key"), f"规格参数缺 key: {opt}"
            values = opt.get("values")
            assert isinstance(values, list) and values, f"参数「{opt['key']}」没有可选值"
            assert all(isinstance(v, str) for v in values), \
                f"参数「{opt['key']}」的取值不是字符串: {values[:3]}"


class TestSkuConsistency:
    def test_detail_sku_list_matches_search(self, api, sample):
        """P1：详情页 skuList 必须包含列表页用的那个 skuId（否则点进详情选不了规格）"""
        step("详情 skuList 一致性")
        body = api.goods_info(sample["goodsId"])
        assert is_ok(body), f"商品详情不可用: {body}"
        detail = body.get("result") or {}
        sku_list = detail.get("skuList") or []
        assert sku_list, "详情缺少 skuList，详情页无法渲染规格"
        ids = {str(s.get("id")) for s in sku_list}
        assert sample["skuId"] in ids, \
            f"列表页 skuId={sample['skuId']} 不在详情的 skuList 中（ids={list(ids)[:5]}）"

    def test_sku_endpoint_matches_detail(self, api, sample):
        """P1：SKU 接口与详情的同一 SKU 字段必须一致（价格/库存分叉是线上事故高发点）"""
        step("SKU 接口 vs 详情一致性")
        detail = api.goods_info(sample["goodsId"]).get("result") or {}
        sku_detail = next((s for s in detail.get("skuList") or []
                           if str(s.get("id")) == sample["skuId"]), None)
        assert sku_detail, "详情里找不到目标 SKU，无法比对"

        sku_body = api.goods_sku(sample["goodsId"], sample["skuId"])
        assert is_ok(sku_body), f"SKU 接口不可用: {sku_body}"
        data = (sku_body.get("result") or {}).get("data") or {}
        assert str(data.get("id")) == sample["skuId"], f"SKU 接口返回了别的规格: {data.get('id')}"

        assert abs(float(data.get("price")) - float(sku_detail.get("price"))) < 1e-6, \
            f"价格分叉：详情 {sku_detail.get('price')} vs SKU 接口 {data.get('price')}"
        assert int(data.get("quantity") or 0) == int(sku_detail.get("quantity") or 0), \
            f"库存分叉：详情 {sku_detail.get('quantity')} vs SKU 接口 {data.get('quantity')}"

    def test_specs_cover_all_skus(self, api, sample):
        """P2：SKU 接口的 specs 是「整个 SPU 的 SKU 矩阵」，不是单 SKU 的规格。

        口径修正（2026-12-02 检测）：
            原断言要求 specs 每一条的 skuId 都等于请求的 skuId，实测误报。
            specs 实际返回该 goods 下全部 5 个 SKU（各带 quantity 与 specValues），
            前端正是用它渲染「规格组合 → 是否售罄」的选择矩阵。
            正确契约是：
              ① specs 的 skuId 集合 == 详情 skuList 集合（规格矩阵不能漏 SKU）
              ② 请求的 skuId 必须在其中（否则用户选中的规格在面板里不存在）
              ③ 每个 spec.quantity 等于同 sku 在详情里的库存（分叉会让置灰判断出错）
        """
        result = api.goods_sku(sample["goodsId"], sample["skuId"]).get("result") or {}
        specs = result.get("specs") or []
        assert specs, "SKU 接口缺少 specs，规格面板无法渲染"

        ids = {str(s.get("skuId")) for s in specs}
        assert sample["skuId"] in ids, f"请求的 sku 不在 specs 中: {ids}"

        detail = api.goods_info(sample["goodsId"]).get("result") or {}
        detail_skus = {str(s.get("id")): s for s in (detail.get("skuList") or [])}
        assert ids == set(detail_skus), \
            f"specs 与详情 skuList 不一致: specs={ids} 详情={set(detail_skus)}"

        for spec in specs:
            assert int(spec.get("quantity") or 0) >= 0, f"库存为负: {spec.get('quantity')}"
            sku = detail_skus[str(spec["skuId"])]
            assert int(spec.get("quantity") or 0) == int(sku.get("quantity") or 0), \
                f"库存分叉: spec {spec.get('quantity')} vs 详情 {sku.get('quantity')}"


class TestHotWords:
    def test_hot_words_contract(self, api):
        """P1：热搜词为字符串数组、无空串、无重复（重复会让搜索页出现两个一样的词）"""
        step("GET /goods/goods/hot-words")
        body = api.hot_words(5)
        assert is_ok(body), f"热搜词接口不可用: {body}"
        words = body.get("result")
        assert isinstance(words, list) and words, f"热搜词为空: {words}"
        assert all(isinstance(w, str) and w.strip() for w in words), f"热搜词含空值: {words}"
        dup = {w for w in words if words.count(w) > 1}
        assert not dup, f"热搜词重复: {dup}"

    def test_hot_words_respect_count(self, api):
        """P2：count 参数必须生效（多返回会让搜索页热搜区撑破布局）"""
        words = api.hot_words(2).get("result") or []
        assert len(words) <= 2, f"count=2 却返回了 {len(words)} 个热搜词: {words}"
