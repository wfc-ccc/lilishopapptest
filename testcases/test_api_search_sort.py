# -*- coding: utf-8 -*-
"""接口层：结果页数据契约（排序 / 筛选组合 / 分类树 / 关键词归一化）。

为什么单独一份：
    现有搜索用例验证的是「有没有结果、字段全不全」，而结果页顶部的三档排序、
    左侧分类筛选、输入框里的关键词，恰恰是用户每一步都在点的东西。
    这些参数「传了等于没传」不会报错、不会 500，只会让列表顺序和数量不对，
    所以必须用「顺序」和「集合关系」去断言，而不是看 200。

实测基线（演示环境 2026-12-02）：
    1) 排序参数不生效：13 种写法（price asc / price_asc / price,asc / sortBy / sortField / orderBy …）
       返回的价格序列与默认查询逐条相同，首条恒为 111.0（库内明确存在 0.01 元商品）→ BUG-007
    2) 关键词前后空格未 trim：'手机' 979 条，' 手机 ' 27 条，'   ' 22 条 → BUG-008
    3) 关键词 % / _ 未转义：两者都返回全量 24086 条（等同空关键词）→ BUG-009
"""
import pytest

from api.lilishop_client import is_ok, records_of
from utils.logger import log, step

pytestmark = pytest.mark.api


def _total(api, **kwargs) -> int:
    """取某个搜索条件的 total（只取 1 条记录，减少取数开销）"""
    body = api.search_goods(page=1, size=1, **kwargs)
    assert is_ok(body), f"搜索失败: {body.get('code')} {body.get('message')}"
    return int((body.get("result") or {}).get("total") or 0)


def _price_series(api, size: int = 20, **kwargs) -> list:
    recs = records_of(api.search_goods(page=1, size=size, **kwargs))
    assert recs, f"搜索无结果，无法校验排序: {kwargs}"
    return [float(r["price"]) for r in recs]


def _iter_nodes(nodes, parent_level=None):
    """深度优先遍历分类树，产出 (节点, 父级 level)"""
    for node in nodes:
        yield node, parent_level
        yield from _iter_nodes(node.get("children") or [], node.get("level"))


@pytest.fixture(scope="module")
def root_category(api):
    """一级分类第一项（分类页左侧第一个入口）"""
    body = api.categories(0)
    assert is_ok(body) and body.get("result"), f"分类树接口不可用: {body}"
    return body["result"][0]


@pytest.fixture(scope="module")
def leaf_categories(api):
    """全部叶子分类（没有 children 的节点），用于「点到底能不能出商品」"""
    body = api.categories(0)
    assert is_ok(body) and body.get("result")
    leaves = [n for n, _ in _iter_nodes(body["result"]) if not (n.get("children") or [])]
    assert leaves, "分类树里没有叶子节点，分类页无法下钻"
    return leaves


class TestSortParam:
    @pytest.mark.p1
    @pytest.mark.xfail(
        reason="BUG-007 排序参数不生效：价格/销量排序返回的价格序列与综合排序逐条相同",
        strict=False)
    def test_price_asc_orders_by_price(self, api):
        """价格升序后，整页价格必须单调不减，且首条接近全场最低价。

        为什么这是缺陷而不是「数据恰好同价」：
            ① 演示库里明确存在 0.01 元的商品（默认第 7 条就是），升序首条却不是它；
            ② 13 种常见写法（price asc / price_asc / price,asc / price:asc / sortBy /
               sortField / orderBy / sales desc …）返回的价格序列与默认查询逐条一致；
            ③ 换 pageSize=20 再取，第 6 条开始出现 10.0、0.01 的跳变，说明排序键根本没参与查询。
        结论：后端没有消费 sort 参数，App 结果页点「价格」不会有任何反应。
        """
        step("价格升序校验")
        prices = _price_series(api, size=20, sort="price asc")
        assert all(prices[i] <= prices[i + 1] for i in range(len(prices) - 1)), \
            f"价格升序排序未生效: {prices[:8]}"
        assert prices[0] == min(prices), f"升序首条不是最低价: {prices[0]} vs {min(prices)}"

    @pytest.mark.p2
    def test_illegal_sort_value_degrades_to_default(self, api):
        """非法排序值不能让搜索崩掉或返回空列表：应降级为默认排序。

        这是排序参数的正向契约——它是可选参数，客户端拼错不该影响主链路；
        实测返回 200 且正常返回 5 条，符合预期。
        """
        step("非法 sort 值")
        body = api.search_goods(page=1, size=5, sort="not_a_field desc")
        assert is_ok(body), f"非法排序值把搜索打成 {body.get('code')}"
        assert len(records_of(body)) == 5, "非法排序值导致结果为空"

    @pytest.mark.p2
    def test_default_order_stable_between_calls(self, api):
        """同一请求连续两次，返回顺序必须一致。

        与 BUG-001（跨页重复）不同，这条只看「同一页两次调用之间是否漂移」：
        ES 在 _score 相同且没有稳定排序键时，索引段合并 / 副本切换会让顺序变化，
        用户看到的就是「下拉刷新一下，商品全换了位置」。
        """
        step("默认排序稳定性")
        first = [r["goodsId"] for r in records_of(api.search_goods(page=1, size=10))]
        second = [r["goodsId"] for r in records_of(api.search_goods(page=1, size=10))]
        assert first == second, f"两次请求顺序不一致，前 3 条 {first[:3]} vs {second[:3]}"


class TestFilterCombination:
    @pytest.mark.p1
    def test_keyword_and_category_intersect(self, api, root_category):
        """关键词 + 分类组合筛选必须落在两个条件的交集里。

        判据用集合关系而不是写死数字（商品每天在变）：
            组合 total ≤ min(关键词 total, 分类 total)，且 > 0。
        若组合总数等于关键词总数，说明分类条件被静默忽略——用户点了「数码办公」，
        看到的仍是全网「手机」，前端还会以为筛选成功。

        实测：全量 24086 / 分类 6410 / 关键词 979 / 组合 905，交集关系成立。
        """
        step(f"筛选组合收敛: 关键词 + 分类[{root_category['name']}]")
        kw_total = _total(api, keyword="手机")
        cat_total = _total(api, category_id=root_category["id"])
        combo_total = _total(api, keyword="手机", category_id=root_category["id"])

        assert kw_total > 0 and cat_total > 0, "单条件就无结果，无法验证交集"
        assert combo_total > 0, "两个单条件都有结果，交集却为 0（筛选项之间可能互斥）"
        assert combo_total <= min(kw_total, cat_total), \
            f"组合 {combo_total} 超过单条件 {min(kw_total, cat_total)}，筛选条件未同时生效"

    @pytest.mark.p2
    def test_unknown_category_returns_empty_not_all(self, api):
        """不存在的分类 id 必须返回 0 条，不能退化成「全量商品」。

        这是筛选接口最典型的错误实现：条件解析失败 → 直接忽略该条件 → 返回全量。
        前端会显示「筛选成功但商品还是很多」，用户以为分类里什么都有，属于静默错误。
        """
        step("无效分类 id")
        total = _total(api, category_id="999999999999999999")
        full = _total(api)
        assert total == 0, f"无效分类返回 {total} 条（全量 {full}），筛选条件被静默忽略"


class TestCategoryTree:
    @pytest.mark.p1
    def test_level_is_continuous(self, api):
        """分类树层级必须自洽：子级 level = 父级 level + 1，且树至少三级。

        为什么不断言「一级就是 0」：
            历史数据里出现过 level=1 的一级分类（手机通讯），基址不统一；
            能确定且对前端有意义的只有「相邻两级必须差 1」，否则分类页的缩进/面包屑会错位。

        实测：根 0 / 二级 1 / 三级 2，共 9 个一级分类、567 个叶子，最大深度 3 层。
        """
        step("分类树层级自洽")
        body = api.categories(0)
        assert is_ok(body) and body.get("result")
        nodes = list(_iter_nodes(body["result"]))
        assert len(nodes) >= 5, f"分类树节点过少（{len(nodes)}），疑似只返回一级"

        max_level = max(int(n.get("level") or 0) for n, _ in nodes)
        assert max_level >= 2, f"分类树最大层级只有 {max_level}，不足三级，分类页无法下钻到底"

        for node, parent_level in nodes:
            assert isinstance(node.get("level"), int), f"分类 level 非整数: {node.get('name')}"
            if parent_level is None:
                assert node["level"] in (0, 1), \
                    f"一级分类 level 超出预期: {node.get('name')} -> {node['level']}"
            else:
                assert node["level"] == parent_level + 1, \
                    f"层级不连续: {node.get('name')} level={node['level']} 父级={parent_level}"

    @pytest.mark.p1
    def test_leaf_category_has_goods(self, api, leaf_categories):
        """叶子分类必须能查到商品：这是「分类页一路点到底不会空手」的最小保证。

        抽样前 10 个叶子，要求至少 8 个有商品：
            留 20% 容错，是因为运营新开的叶子分类可能还没铺货，写死 100% 会变成假警报；
            但低于 80% 就说明分类树与商品索引脱节，用户点进去看到空列表。

        实测：抽样 12 个叶子全部有商品（手机 4735、对讲机 368、单反相机 88…）。
        """
        step("叶子分类商品覆盖")
        sample = leaf_categories[:10]
        empty = [n["name"] for n in sample if _total(api, category_id=n["id"]) == 0]
        log.info(f"叶子分类抽样 {len(sample)} 个，空分类: {empty}")
        assert len(empty) <= 2, f"叶子分类无商品（{len(empty)}/{len(sample)}）: {empty}"


class TestKeywordNormalization:
    @pytest.mark.p2
    @pytest.mark.xfail(
        reason="BUG-008 关键词前后空格未归一化：' 手机 ' 27 条 vs '手机' 979 条",
        strict=False)
    def test_surrounding_spaces_are_trimmed(self, api):
        """关键词前后空格必须被 trim：用户从聊天/文档里复制的词几乎都带空格。

        实测差异不是「正常波动」：'手机' 979 条，' 手机 ' 只有 27 条（约 1/36），
        '   ' 甚至能搜出 22 条商品名里带空格的商品——说明空格被当成检索词组的一部分，
        而不是被忽略。用户体验是「同一个词，粘过来就搜不到东西」。
        """
        step("关键词空格归一化")
        plain = _total(api, keyword="手机")
        padded = _total(api, keyword=" 手机 ")
        assert plain > 0, "基线关键词无结果，无法比较"
        assert padded >= plain * 0.9, \
            f"带空格 {padded} 条 vs 不带空格 {plain} 条，空格未被 trim"

    @pytest.mark.p2
    @pytest.mark.xfail(
        reason="BUG-009 关键词通配符未转义：'%' / '_' 返回全量商品",
        strict=False)
    def test_wildcard_chars_do_not_match_everything(self, api):
        """% 与 _ 是查询语法字符，作为关键词必须被转义成普通字符。

        实测两者都返回全量 24086 条（与空关键词完全一致），说明字符被原样拼进了
        ES query_string；而商品名里并不存在 %，正确行为应是 0 条。
        这类不转义除了让搜索结果错乱，还给了外部构造昂贵查询（*、?、布尔组合）的空间，
        属于「输入未转义」类问题，和 SQL 注入是同一种思维。
        """
        step("通配符关键词")
        full = _total(api)
        for char in ("%", "_"):
            assert _total(api, keyword=char) == 0, \
                f"关键词 {char!r} 返回全量（{full} 条），通配符未被转义"
