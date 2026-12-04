# -*- coding: utf-8 -*-
"""故障注入 + 性能基线（接口层）。

为什么放在接口层：故障注入改的是「网络/参数/凭据」，UI 层做同样的注入要断网、改 host，
既慢又会污染 App 状态；接口层注入可以精确控制且可重复。
"""
import concurrent.futures
import socket
import time

import requests

import pytest

from api.lilishop_client import LilishopClient, is_ok
from settings import Env
from utils.goods_sampler import sellable_goods
from utils.logger import step

pytestmark = pytest.mark.api


class TestFaultInjection:
    @pytest.mark.fault
    def test_timeout_is_surfaced(self):
        """超时注入：把请求打到一个「只接受连接、永不响应」的本地端口，
        封装层必须抛出超时异常，不能静默返回空数据。

        为什么不用「把 timeout 调小去打演示环境」：响应时延本身不稳定（实测 150ms~2s），
        那种写法会时好时坏。故障注入必须自己造故障，不能指望线上环境配合。
        """
        step("本地假服务器注入读超时")
        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(5)  # 只 backlog，不 accept、不响应
        port = server.getsockname()[1]
        try:
            client = LilishopClient(base_url=f"http://127.0.0.1:{port}/buyer", timeout=1)
            with pytest.raises(requests.exceptions.Timeout):
                client.request("GET", "/goods/goods/search",
                               params={"pageNumber": 1, "pageSize": 5})
        finally:
            server.close()

    @pytest.mark.fault
    def test_invalid_token_not_500(self):
        """错误凭据注入：伪造 token 访问受保护接口，必须是 4xx 鉴权失败，不能 500"""
        step("伪造 token")
        client = LilishopClient(token="invalid-token-for-test")
        resp = client.get("/trade/carts/all")
        assert resp.status_code in (401, 403), f"非法 token 返回 {resp.status_code}，应为 401/403"
        assert resp.status_code != 500

    # 注入样本（SQL / 路径穿越 / XSS / 空字节 / 溢出 / 多字节）已抽到
    # data/injection_payloads.json，由 test_api_search_matrix.py::TestInjectionMatrix 覆盖。

    @pytest.mark.fault
    def test_duplicate_query_params(self):
        """重复参数注入：pageSize 传两次，服务端应取其一且不崩"""
        step("重复 pageSize 参数")
        url = f"{Env.BUYER_API}/goods/goods/search?pageNumber=1&pageSize=5&pageSize=1000"
        resp = requests.get(url, headers={"uuid": "dup-test"}, timeout=Env.API_TIMEOUT)
        assert resp.status_code == 200
        body = resp.json()
        assert is_ok(body)
        assert body["result"]["size"] <= 100, "重复参数绕过上限保护"


class TestStability:
    @pytest.mark.p2
    def test_concurrent_search_no_5xx(self):
        """并发稳定性：20 并发搜索，全部成功（关注 5xx 与超时，不关心具体商品）"""
        step("20 并发搜索")
        error_list = []

        def worker(i):
            try:
                c = LilishopClient(timeout=8)
                resp = c.get("/goods/goods/search",
                             params={"pageNumber": (i % 5) + 1, "pageSize": 5})
                if resp.status_code >= 500 or not is_ok(c.body(resp)):
                    return (i, resp.status_code, resp.text[:80])
            except Exception as e:
                return (i, type(e).__name__, str(e)[:80])
            return None

        with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
            for r in pool.map(worker, range(20)):
                if r:
                    error_list.append(r)
        assert not error_list, f"并发失败 {len(error_list)} 例: {error_list[:3]}"


class TestPerformance:
    @pytest.mark.p2
    def test_search_response_time(self):
        """性能基线：搜索接口 P95 < 1500ms（连测 5 次取最大），超阈值说明索引/缓存退化"""
        step("搜索接口耗时采样")
        client = LilishopClient()
        costs = []
        for i in range(5):
            start = time.perf_counter()
            body = client.search_goods(page=(i % 3) + 1, size=10)
            costs.append(time.perf_counter() - start)
            assert is_ok(body)
        worst = max(costs) * 1000
        avg = sum(costs) / len(costs) * 1000
        print(f"[性能] 搜索接口 avg={avg:.0f}ms max={worst:.0f}ms 明细={[f'{c*1000:.0f}' for c in costs]}")
        assert worst < 1500, f"搜索最慢 {worst:.0f}ms，超过 1500ms 基线"

    @pytest.mark.p2
    def test_detail_response_time(self, api):
        """详情接口基线 < 800ms（详情页首屏直接依赖它）"""
        step("详情接口耗时")
        picked = sellable_goods(api, count=1)
        assert picked, "没有可售商品，无法采样详情耗时"
        start = time.perf_counter()
        body = api.goods_info(picked[0]["goodsId"])
        cost = (time.perf_counter() - start) * 1000
        assert is_ok(body)
        print(f"[性能] 详情接口 {cost:.0f}ms")
        assert cost < 800, f"详情接口 {cost:.0f}ms，超过 800ms 基线"
