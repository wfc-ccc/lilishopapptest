# -*- coding: utf-8 -*-
"""登录域负向矩阵：错误凭据不得换到 token。

为什么单独成文件：
    登录是唯一「公开但涉及凭据」的接口，它的错误处理是安全底线——
    失败必须给业务错误码、必须不返回 token、必须不返回任何用户对象。
    之前只有一条「缺 uuid → 400」的 header 用例，错误凭据这条最重要路径是空的。

实测（演示环境 2026-12-03）：
    三种错误输入（验证码错 / 手机号格式非法 / 完全不传 code）都返回
    HTTP 400 + code=80210 +「短信验证码错误」，result 为 null。
    → 「非法手机号」被当成「验证码错误」，参数格式校验缺失，记为观察项；
      但安全性没问题：三种情况都没换到 token，这是本文件要守住的红线。
"""
import pytest

from settings import Account

pytestmark = [pytest.mark.api, pytest.mark.p2]

FORM = {"Content-Type": "application/x-www-form-urlencoded"}


def _login(api, data: dict):
    """直接发 smsLogin（MemberMixin 的封装不带自定义 header，这里需要 form 编码）"""
    return api.request("POST", "/passport/member/smsLogin", data=data, headers=FORM)


def _token_fields(body: dict) -> list:
    """响应里任何形似 token 的字段都算泄漏（result.token / accessToken / token）"""
    found = []
    result = body.get("result")
    if isinstance(result, dict):
        found += [k for k in ("token", "accessToken", "access_token") if k in result]
    found += [k for k in ("token", "accessToken", "access_token") if k in body]
    return found


class TestSmsLoginNegative:
    @pytest.mark.parametrize("case, data", [
        ("wrong-code", {"mobile": Account.MOBILE, "code": "000000"}),
        ("invalid-mobile", {"mobile": "abc", "code": Account.SMS_CODE}),
        ("missing-code", {"mobile": Account.MOBILE}),
    ], ids=["wrong-code", "invalid-mobile", "missing-code"])
    def test_bad_credentials_are_rejected_without_token(self, api, case, data):
        """错误凭据：HTTP 4xx + 业务码非 200 + 不返回任何 token

        只断言「不能登录成功 + 不泄露凭据」，不绑定具体错误码文案——
        错误码会随产品迭代变化，安全底线不会。
        """
        resp = _login(api, data)
        body = api.body(resp)
        assert 400 <= resp.status_code < 500, \
            f"[{case}] 错误凭据应返回 4xx（不是 5xx、更不是 200），实际 {resp.status_code}"
        assert body.get("code") != 200 and body.get("success") is not True, \
            f"[{case}] 错误凭据居然登录成功: {body}"
        assert not _token_fields(body), f"[{case}] 登录失败却返回了 token 字段: {body}"
        assert not isinstance(body.get("result"), dict) or not body["result"], \
            f"[{case}] 登录失败仍返回了用户对象: {body.get('result')}"

    def test_failure_message_is_readable_not_internal(self, api):
        """失败提示必须是给用户看的中文文案，不能是 Java 异常/内部类名"""
        body = api.json("POST", "/passport/member/smsLogin",
                        data={"mobile": Account.MOBILE, "code": "000000"}, headers=FORM)
        msg = body.get("message") or ""
        assert msg.strip(), "登录失败没有任何提示文案，用户不知道该怎么办"
        for leak in ("java.", "Exception", "com.lili", "NullPointer"):
            assert leak not in msg, f"登录失败提示泄露内部实现: {msg}"
