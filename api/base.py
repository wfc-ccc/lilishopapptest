# -*- coding: utf-8 -*-
"""接口层基础设施：HTTP 会话、uuid/签名、响应解析、断言辅助。

为什么单独抽一层：
    商品 / 交易 / 订单 / 会员四个域的差异只在「路径和参数」，而鉴权 header、签名、
    超时、非 JSON 兜底是完全一致的。把这些收敛到 ApiClient，域模块只写业务方法，
    避免每个域复制一遍 header 逻辑（header 漏一个 uuid 就会全站 400）。

对齐前端 utils/request.js 的真实行为：
  - header 必带 uuid（缺失服务端直接 400，因为验证码/会话靠它绑定）
  - header 带 clientType（APP / PC / H5）
  - 需要登录的接口带 accessToken，并在 query 追加 nonce / timestamp / sign
    其中 sign = md5(nonce + timestamp + accessToken)
"""
from __future__ import annotations

import hashlib
import random
import string
import time
import uuid as uuidlib
from typing import Any, Optional

import requests

from settings import Env

SUCCESS_CODE = 200


class ApiClient:
    """一个会话 = 一个 uuid；所有域客户端共享这套 transport。"""

    def __init__(self, base_url: str = Env.BUYER_API, token: Optional[str] = None,
                 timeout: int = Env.API_TIMEOUT):
        self.base_url = base_url.rstrip("/")
        self.token = token or ""
        self.timeout = timeout
        self.uuid = str(uuidlib.uuid4())        # 会话级 uuid，登录/验证码链路靠它绑定
        self.session = requests.Session()
        self.session.headers.update({
            "uuid": self.uuid,
            "clientType": "APP",
            "User-Agent": "lilishop-autotest/1.0 (pytest)",
            "Accept": "application/json",
        })
        if self.token:
            self.session.headers["accessToken"] = self.token

    # ------------------------------------------------------------------ 基础设施
    def _sign_params(self) -> dict:
        """带 token 时服务端会校验签名；公开接口不校验但仍会带 uuid"""
        if not self.token:
            return {}
        nonce = "".join(random.choices(string.ascii_lowercase + string.digits, k=6))
        timestamp = int(time.time())
        sign = hashlib.md5(f"{nonce}{timestamp}{self.token}".encode()).hexdigest()
        return {"nonce": nonce, "timestamp": timestamp, "sign": sign}

    def request(self, method: str, path: str, params: Optional[dict] = None,
                data: Optional[dict] = None, headers: Optional[dict] = None,
                raw: bool = False) -> requests.Response:
        """发请求并返回原始响应（状态码、耗时、body 都留给用例断言）"""
        url = f"{self.base_url}/{path.lstrip('/')}"
        merged_params = dict(params or {})
        merged_params.update(self._sign_params())
        return self.session.request(
            method=method.upper(), url=url,
            params=merged_params or None,
            data=data,
            headers=headers,
            timeout=self.timeout,
            allow_redirects=True,
        )

    def get(self, path: str, params: Optional[dict] = None) -> requests.Response:
        return self.request("GET", path, params=params)

    def post(self, path: str, data: Optional[dict] = None,
             form: bool = False) -> requests.Response:
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if form else None
        return self.request("POST", path, data=data, headers=headers)

    def delete(self, path: str, params: Optional[dict] = None) -> requests.Response:
        return self.request("DELETE", path, params=params)

    @staticmethod
    def body(resp: requests.Response) -> dict:
        """安全解析 JSON：非 JSON 响应给空 dict，避免用例因解析异常崩掉"""
        try:
            return resp.json()
        except ValueError:
            return {}

    def json(self, method: str, path: str, **kwargs) -> dict:
        return self.body(self.request(method, path, **kwargs))


# ---------------------------------------------------------------- 断言辅助
def code_of(body: dict) -> Any:
    """统一取业务码：部分网关异常返回 {status, error} 结构，这里都要能识别"""
    return body.get("code", body.get("status"))


def is_ok(body: dict) -> bool:
    return code_of(body) == SUCCESS_CODE


def records_of(body: dict, key: str = "result") -> list:
    """分页接口的记录列表，兼容 result.records 与直接数组两种形态"""
    result = body.get(key) or {}
    if isinstance(result, list):
        return result
    return result.get("records") or []
