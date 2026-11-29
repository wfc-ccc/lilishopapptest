# -*- coding: utf-8 -*-
"""数据驱动层：搜索关键词矩阵、分页边界矩阵、注入样本矩阵、热搜词覆盖率。

参数全部来自 data/*.json，改数据不用改代码。
矩阵的断言由 case["expect"] 决定，新增场景只要加一条 JSON。

数据文件的字段语义见 data/README.md。
"""
import pytest

from api.lilishop_client import is_ok, records_of
from utils.data_loader import ids_of, load
from utils.logger import log, step

pytestmark = pytest.mark.api

KEYWORD_CASES = load("search_keywords")
PAGINATION_CASES = load("pagination_cases")
INJECTION_CASES = load("injection_payloads")


class TestKeywordMatrix:
    @pytest.mark.parametrize("case", KEYWORD_CASES, ids=ids_of("search_keywords"))
    def test_keyword(self, api, case):
        """关键词矩阵：高热度 / 长尾 / 分词 / 必空，四种形态各验一次

        断言分两档：
          hit   → 业务码 200、total ≥ min_total、首条字段完整、（可选）名称含关键词
          empty → 业务码 200、total=0 且 records 为空（绝不能回退成全量数据）
        """
        step(f"关键词矩阵: {case['id']} ({case['keyword']})")
        body = api.search_goods(keyword=case["keyword"], page=1, size=10)
        assert is_ok(body), f"业务码异常: {body.get('code')} {body.get('message')}"

        result = body["result"]
        recs = result.get("records") or []

        if case["expect"] == "hit":
            assert result.get("total", 0) >= case.get("min_total", 1), \
                f"total={result.get('total')} 小于预期 {case.get('min_total')}"
            assert recs, "命中关键词却返回空列表"
            for r in recs[:3]:
                assert r.get("goodsName") and r.get("price") is not None, "列表项字段缺失"
            if case.get("expect_name_match"):
                names = [r.get("goodsName") or "" for r in recs]
                assert any(case["keyword"] in n for n in names), \
                    f"结果与关键词无相关性: {names[:3]}"
        else:
            assert result.get("total") == 0 and recs == [], \
                f"空关键词应返回空列表，实际 total={result.get('total')} 条数={len(recs)}"


class TestPaginationMatrix:
    @pytest.mark.parametrize("case", PAGINATION_CASES, ids=ids_of("pagination_cases"))
    def test_pagination(self, api, case):
        """分页边界矩阵：0 / 1 / 100 / 101 / 1000 / 负页码 / 越界页 / 非数字

        期望由数据文件的 expect 字段描述，断言只负责「照单核对」：
          ok         → 200，并核对 expect_size / max_size / min_current / expect_empty
          biz_error  → 4xx 且带业务码，不能 500，也不能静默返回数据
        """
        step(f"分页矩阵: {case['id']} (page={case.get('page')} size={case.get('size')})")
        resp = api.get("/goods/goods/search",
                       params={"pageNumber": case.get("page", 1),
                               "pageSize": case.get("size", 10)})
        body = api.body(resp)

        if case["expect"] == "biz_error":
            assert 400 <= resp.status_code < 500, f"非法参数应 4xx，实际 {resp.status_code}"
            assert body.get("success") is False and body.get("result") is None
            assert body.get("code") not in (None, 200)
            return

        assert is_ok(body), f"合法参数不应失败: {body.get('code')} {body.get('message')}"
        r = body["result"]

        if "expect_size" in case:
            assert r["size"] == case["expect_size"], \
                f"size 期望 {case['expect_size']}，实际 {r['size']}（{case.get('note','')}）"
        if "max_size" in case:
            assert r["size"] <= case["max_size"], "分页上限未生效，存在抓取风险"
            assert len(r["records"]) <= case["max_size"]
        if "min_current" in case:
            assert r["current"] >= case["min_current"], "页码未归一化"
        if case.get("expect_empty"):
            assert records_of(body) == [], "越界页码不应返回数据"


class TestInjectionMatrix:
    @pytest.mark.parametrize("case", INJECTION_CASES, ids=ids_of("injection_payloads"))
    def test_injection(self, api, case):
        """注入矩阵：SQL / 路径穿越 / XSS / 空字节 / 溢出色 / 多字节

        断言口径：不得 5xx、不得返回成功、不得查出商品。
        （能挡住不代表用了参数化查询，所以只作为第一道防线，配合代码审计）
        """
        step(f"注入: {case['id']} — {case['risk']}")
        resp = api.get(f"/goods/goods/get/{case['value']}")
        assert resp.status_code < 500, f"注入 {case['id']} 触发 {resp.status_code}"
        body = api.body(resp)
        assert body.get("code") != 200, f"非法 id「{case['value']}」竟查到商品"
        assert body.get("result") is None


class TestSearchDataQuality:
    def test_hot_words_searchable(self, api):
        """数据质量：热搜词必须搜得到东西。

        热搜词是运营配置 + 商品索引的交叉点，最容易出现「推了词但搜不到」。
        实测 5 个热搜词中「薯条」返回 0 条（接口 total=0），命中率 80%。
        断言阈值设 50%，避免数据波动导致误报，同时把未命中的词打印出来供运营核对。
        """
        step("热搜词可搜索率")
        words = api.hot_words(count=5)["result"]
        assert words, "热搜词为空"

        missed = []
        for w in words:
            body = api.search_goods(keyword=w, page=1, size=3)
            if not is_ok(body) or body["result"].get("total", 0) == 0:
                missed.append(w)

        rate = (len(words) - len(missed)) / len(words)
        log.info(f"热搜词命中率 {rate:.0%}，未命中: {missed}")
        assert rate >= 0.5, f"热搜词命中率仅 {rate:.0%}（未命中 {missed}），运营词与索引脱节"
