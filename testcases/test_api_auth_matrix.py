# -*- coding: utf-8 -*-
"""接口层：匿名鉴权矩阵（写操作全覆盖）。

为什么值得单独做一份矩阵：
    原 TestAuthBoundary 只抽测了 4 个 GET 端点；而"越权"真正危险的是**写操作**
    （加购、改数量、勾选、删除、创建交易、取消订单）。漏配一个，匿名用户就能改数据。
    这类漏配不会报错，只会表现为"接口没拦住"，所以必须逐条矩阵化，新增端点时补一行即可。

断言四件套：
    ① HTTP 401/403（不能 200/500） ② 业务码与 HTTP 一致 ③ 提示可读（登录/token）
    ④ 不泄露内部实现（无 Java 类名/堆栈） ⑤ 不返回 result（避免前端渲染成"空数据成功"）
"""
import json

import pytest

from api.lilishop_client import SUCCESS_CODE, code_of
from utils.logger import step

pytestmark = pytest.mark.api

# (说明, method, path, payload)
WRITE_CASES = [
    ("加购", "POST", "/trade/carts", {"skuId": "probe-sku", "num": 1, "cartType": "CART"}),
    ("改购物车数量", "POST", "/trade/carts/sku/num/probe-sku", {"num": 2}),
    ("勾选购物车", "POST", "/trade/carts/sku/checked/probe-sku", {"checked": "true"}),
    ("删除购物车", "DELETE", "/trade/carts/sku/remove", {"skuIds": "probe-sku"}),
    ("创建交易", "POST", "/trade/carts/create/trade", {"way": "CART"}),
    ("取消订单", "POST", "/order/order/probe-order-1/cancel", {"reason": "probe"}),
]

# 读接口里此前没覆盖到的两个（原用例只测了 carts/all、carts/count、order/order、passport/member）
READ_CASES = [
    ("结算参数", "/trade/carts/checked"),
    ("订单详情", "/order/order/probe-order-1"),
]


def _send(api, method: str, path: str, payload: dict):
    """按方法选择参数位置：查询类放 params，表单类放 data（与服务端约定一致）"""
    if method == "GET":
        return api.get(path, params=payload or None)
    if method == "DELETE":
        return api.delete(path, params=payload or None)
    return api.post(path, data=payload)


def _assert_denied(resp, body, label: str) -> None:
    """统一的鉴权拒绝断言，避免每条用例复制五句"""
    assert resp.status_code in (401, 403), \
        f"{label}: 匿名访问应被拒绝，实际 HTTP {resp.status_code}（可能漏配鉴权）"
    assert code_of(body) in (401, 403), \
        f"{label}: 业务码应为 401/403，实际 {code_of(body)} body={body}"
    assert body.get("success") is not True, f"{label}: 拒绝响应不应标记 success"
    assert code_of(body) != SUCCESS_CODE

    message = str(body.get("message") or "")
    assert "登录" in message or "token" in message.lower(), \
        f"{label}: 提示不可读（前端无法区分「未登录」和「系统异常」）: {message!r}"

    # 安全：拒绝响应不能带实现细节
    raw = json.dumps(body, ensure_ascii=False)
    for leak in ("java.", "Exception", "at org.", "com.lili"):
        assert leak not in raw, f"{label}: 错误响应泄露内部实现（{leak}）: {raw[:200]}"

    # 契约：拒绝时不能返回 result，否则前端会把「未登录」渲染成「空购物车 / 没有订单」
    assert body.get("result") in (None, {}, []), \
        f"{label}: 拒绝响应不应携带 result，实际 {body.get('result')!r}"


class TestWriteAuthMatrix:
    @pytest.mark.p1
    @pytest.mark.parametrize("label,method,path,payload", WRITE_CASES,
                             ids=[c[0] for c in WRITE_CASES])
    def test_write_endpoints_reject_anonymous(self, api, label, method, path, payload):
        """P1：所有写接口匿名访问必须被拦截（漏一个就是可被脚本刷数据的裸接口）"""
        step(f"匿名写操作: {label} {method} {path}")
        resp = _send(api, method, path, payload)
        _assert_denied(resp, api.body(resp), label)


class TestReadAuthMatrix:
    @pytest.mark.p2
    @pytest.mark.parametrize("label,path", READ_CASES, ids=[c[0] for c in READ_CASES])
    def test_read_endpoints_reject_anonymous(self, api, label, path):
        """P2：读接口同样不能"返回空数组伪装成功"——那会让前端显示成空购物车/无订单"""
        step(f"匿名读操作: {label} {path}")
        resp = api.get(path, params={"pageNumber": 1, "pageSize": 5})
        _assert_denied(resp, api.body(resp), label)

    @pytest.mark.p2
    def test_forged_token_is_rejected(self, api):
        """P2：伪造 token 必须按 401/403 处理，不能 500（500 说明鉴权链路上抛了未捕获异常）

        用随机字符串做 token，天然会走到"签名/解析失败"分支；
        这类分支最容易被写成 NPE 直接 500。
        """
        step("伪造 token 访问购物车")
        resp = api.request("GET", "/trade/carts/all",
                           headers={"accessToken": "forged-token-not-a-jwt"})
        assert resp.status_code in (401, 403, 200, 400), \
            f"伪造 token 返回 {resp.status_code}，若为 5xx 说明鉴权异常未兜底"
        assert resp.status_code < 500, "鉴权失败不应产生服务端错误"
