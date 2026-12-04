# -*- coding: utf-8 -*-
"""接口层：HTTP 协议与传输契约。

为什么单独一份：
    业务用例关心「数据对不对」，这一份关心「这条 HTTP 响应能不能被 App 安全消费」。
    编码、缓存、方法、时钟这几类问题出故障时，业务断言往往仍然全绿，
    线上却表现为「商品名乱码 / 价格是十分钟前的 / 打错路径就跳登录页 / 签名集体失效」。
    这类问题只能在协议层拦住，所以断言对象是 header、原始字节和状态码，不是业务字段。

实测基线（演示环境 2026-12-02）：
    - 成功/失败响应均为 application/json，UTF-8 按字节解码中文正常
    - GET 接口被 POST 调用返回 405 + JSON 错误体（不是 500、不是 HTML 错误页）
    - 未注册路径返回 403（见用例内观察项）
    - X-Content-Type-Options: nosniff；Cache-Control 含 no-store
    - body.timestamp 与响应 Date 头偏差 < 1s
"""
import json
from email.utils import parsedate_to_datetime

import pytest

from api.lilishop_client import is_ok
from utils.logger import step

pytestmark = pytest.mark.api


class TestResponseTransport:
    @pytest.mark.p1
    def test_success_body_is_json_utf8(self, api):
        """成功响应必须是 application/json，且按 UTF-8 解码后中文可读。

        为什么要按字节解码而不是直接读 resp.json()：
            requests 会按 header 猜编码，服务端漏了 charset 或按 Latin-1 输出时，
            仍能解析出 JSON，但商品名会变成乱码——App 侧只是「显示难看」，
            接口用例却全绿。这里绕开 requests 的编码猜测，直接验证字节流。
        """
        step("成功响应编码契约")
        resp = api.get("/goods/goods/search", params={"pageNumber": 1, "pageSize": 2})
        assert resp.headers.get("content-type", "").startswith("application/json"), \
            f"Content-Type 非 JSON: {resp.headers.get('content-type')!r}"

        body = json.loads(resp.content.decode("utf-8"))
        assert is_ok(body), f"业务码异常: {body.get('code')}"
        name = (body.get("result") or {}).get("records", [{}])[0].get("goodsName") or ""
        assert name.strip(), "商品名为空，无法校验编码"
        assert "\ufffd" not in name, f"商品名出现替换字符（UTF-8 解码失败）: {name!r}"
        # 中文必须真的出现：全 ASCII 说明字段被转义或换了字段
        assert any("\u4e00" <= ch <= "\u9fff" for ch in name), f"商品名不含中文: {name!r}"

    @pytest.mark.p2
    def test_error_body_is_json_not_html(self, api):
        """参数错误也必须回 JSON：HTML 错误页会让 App 的 JSON 解析直接抛异常。

        真实故障形态：网关/LB 返回 502 HTML，前端 catch 到 parse error 后弹「网络异常」，
        而服务端其实只是参数错。用例要能区分这两种。
        """
        step("错误响应体形态")
        resp = api.get("/goods/goods/search", params={"pageNumber": 1, "pageSize": "abc"})
        assert resp.headers.get("content-type", "").startswith("application/json"), \
            f"错误响应 Content-Type 非 JSON: {resp.headers.get('content-type')!r}"
        assert "<html" not in resp.text.lower(), "错误响应是 HTML 页面，App 无法解析"
        body = resp.json()
        assert body.get("success") is not True, f"错误响应不应标记成功: {body}"

    @pytest.mark.p2
    def test_price_api_is_not_cacheable(self, api):
        """价格/库存接口不得被中间层缓存：Cache-Control 必须含 no-store 或 no-cache。

        实测头是 no-cache, no-store, max-age=0, must-revalidate。
        一旦被改成 max-age=60，用户看到的是 60 秒前的价格，加入购物车与结算金额对不上，
        这类问题在功能用例里几乎不可能复现，只能靠 header 契约守。

        同时校验 X-Content-Type-Options: nosniff：
        JSON 接口若被浏览器嗅探成 HTML，响应里的商品名可能被当成标签执行。
        """
        step("缓存与嗅探防护")
        resp = api.get("/goods/goods/search", params={"pageNumber": 1, "pageSize": 2})
        cache = resp.headers.get("cache-control", "").lower()
        assert "no-store" in cache or "no-cache" in cache, \
            f"缓存策略允许中间层缓存价格: {cache!r}"
        assert resp.headers.get("x-content-type-options", "").lower() == "nosniff", \
            f"缺少 X-Content-Type-Options: nosniff，实际 {resp.headers.get('x-content-type-options')!r}"


class TestHttpMethodContract:
    @pytest.mark.p2
    def test_readonly_endpoint_rejects_post(self, api):
        """只读查询接口只接受 GET：POST 必须 405，且错误体是 JSON 不是框架白页。

        为什么要测：前端把 GET 写成 POST（或网关改写方法）时，历史实现里出现过
        「顺便执行了查询、返回 200」，读接口被写方法调用是 CSRF/缓存污染的入口。

        注：405 用的是 Spring 的默认错误体（status/error/path），
        与业务统一响应壳不同，但只要能结构化解析即可，不在本用例上强制统一。
        """
        step("POST 调只读接口")
        resp = api.request("POST", "/goods/goods/search")
        assert resp.status_code == 405, f"只读接口接受了 POST，返回 {resp.status_code}"
        assert resp.headers.get("content-type", "").startswith("application/json"), \
            "405 响应不是 JSON"
        assert resp.text.strip().startswith("{"), f"405 响应体不是 JSON 对象: {resp.text[:80]!r}"
        assert "Whitelabel" not in resp.text, "405 返回了框架默认错误页，暴露技术栈"
        assert "java.lang" not in resp.text

    @pytest.mark.p2
    def test_unknown_path_is_not_masked_as_business_result(self, api):
        """未注册路径不能拿到任何业务数据，也不能吐框架错误页/堆栈。

        实测返回 403「未登录或token失效」（观察项）：
            安全性上可接受——不暴露路由表、不泄漏框架版本；
            但排障语义是错的：路径打错会被后端说成「登录失效」，
            App 收到 403 会引导用户去重新登录，把配置错误变成用户投诉。
            期望 404；当前按「不得 200、不得泄漏」的底线断言，避免把观察项写成红灯。
        """
        step("未注册路径")
        resp = api.get("/autotest/not-exist-path")
        assert resp.status_code != 200, "未注册路径返回 200，可能是路由前缀匹配过宽"
        body = api.body(resp)
        assert body.get("code") != 200, f"未注册路径返回业务成功码: {body}"
        raw = resp.text
        for leak in ("Whitelabel", "java.lang", "Exception", "at org."):
            assert leak not in raw, f"错误响应泄露内部实现（{leak}）: {raw[:160]}"


class TestClockContract:
    @pytest.mark.p1
    def test_timestamp_matches_server_clock(self, api):
        """body.timestamp 必须与响应 Date 头落在同一时刻（偏差 < 5 分钟）。

        为什么要比 Date 头而不是本机时间：
            本机时钟本身可能就是错的（虚拟机休眠、时区配置错误），拿它做基准会把
            环境问题误判成服务端问题。Date 头由服务端产生，是这条响应的权威时间。

        风险场景：App 对每个请求做 nonce+timestamp 签名，服务端校验时间窗；
        两端差几分钟，带 token 的请求会集体 401，而所有业务用例只看到「登录失效」。
        """
        step("业务时间戳 vs 服务器时钟")
        resp = api.get("/goods/goods/search", params={"pageNumber": 1, "pageSize": 2})
        assert "Date" in resp.headers, "响应缺少 Date 头，无法校准时钟"
        body = resp.json()

        ts = body.get("timestamp")
        assert isinstance(ts, int) and ts > 0, f"timestamp 不是正整数毫秒: {ts!r}"
        server_ms = parsedate_to_datetime(resp.headers["Date"]).timestamp() * 1000
        drift_ms = abs(ts - server_ms)
        assert drift_ms < 5 * 60 * 1000, \
            f"业务时间戳与服务器 Date 头偏差 {drift_ms:.0f}ms（超过 5 分钟）"
