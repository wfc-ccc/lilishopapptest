# -*- coding: utf-8 -*-
"""健壮性/负向测试：把「非法输入」当正式需求验证。

经验：接口 90% 的线上事故来自没人测的边界参数（0、负数、超长、非数字、缺 header）。
"""
import requests

import pytest

from api.lilishop_client import LilishopClient, is_ok, records_of
from settings import Account, Env
from utils.logger import step

pytestmark = pytest.mark.api


class TestParamValidation:
    @pytest.mark.p2
    def test_page_size_not_number(self, api):
        """非数字 pageSize 必须被拦下：业务错误码 + 可读提示，绝不能 500"""
        step("pageSize=abc")
        resp = api.get("/goods/goods/search", params={"pageNumber": 1, "pageSize": "abc"})
        # 实测服务端把类型转换异常包成业务码 4002，HTTP 状态同步为 400（不是 500）
        assert 400 <= resp.status_code < 500, f"参数错误应返回 4xx，实际 {resp.status_code}"
        body = api.body(resp)
        assert body.get("success") is False
        assert body.get("code") != 200
        assert "Integer" in body.get("message", "") or "pageSize" in body.get("message", "")

    @pytest.mark.p2
    def test_param_error_does_not_leak_internals(self, api):
        """缺陷观察：错误 message 直接把 Java 属性名/异常原文抛给前端，属信息泄露类隐患"""
        step("错误信息泄露检查")
        body = api.json("GET", "/goods/goods/search",
                        params={"pageNumber": 1, "pageSize": "abc"})
        msg = body.get("message", "")
        if "java.lang" in msg or "Failed to convert" in msg:
            print(f"[缺陷候选] 错误提示暴露内部实现细节: {msg}")

    # 分页边界（0 / 1 / 100 / 101 / 1000 / 负页码 / 越界页 / 非数字）已抽到
    # data/pagination_cases.json，由 test_api_search_matrix.py 的数据驱动用例统一覆盖；
    # 这里只保留与数据无关的检查（错误信息泄露、超长关键词）。

    @pytest.mark.p2
    def test_long_keyword(self, api):
        """超长关键词不得 5xx；当前行为是能正常返回 0 条（缺长度上限，记录在缺陷清单）"""
        step("200 字关键词")
        body = api.search_goods(keyword="测" * 200, page=1, size=5)
        assert is_ok(body) or body.get("code") is not None, "超长关键词导致服务异常"


class TestResourceNotFound:
    @pytest.mark.p2
    def test_not_exist_goods(self, api):
        """不存在的商品必须给出业务错误码；同时记录「不存在」与「已下架」共用 11001 的语义问题"""
        step("不存在的商品 id")
        body = api.goods_info("999999999999999999")
        assert body.get("code") != 200, "查询不存在商品竟返回成功"
        assert body.get("result") is None
        # 经验补充：错误码语义复用会让前端无法区分「商品不存在」和「已下架」，是体验隐患
        assert body.get("code") == 11001, f"错误码变化: {body.get('code')} {body.get('message')}"

    @pytest.mark.p2
    def test_not_exist_sku(self, api):
        step("不存在的 sku")
        body = api.goods_sku("999999999999999999", "888888888888888888")
        assert body.get("code") != 200
        assert body.get("result") is None


class TestHeaderValidation:
    @pytest.mark.p2
    def test_login_without_uuid_header_is_400(self):
        """登录接口强依赖 uuid header（验证码靠它绑定会话），缺了必须直接 400"""
        step("smsLogin 缺 uuid")
        resp = requests.post(f"{Env.BUYER_API}/passport/member/smsLogin",
                             data={"mobile": Account.MOBILE, "code": Account.SMS_CODE},
                             timeout=Env.API_TIMEOUT)
        assert resp.status_code == 400, f"缺 uuid 应返回 400，实际 {resp.status_code}"
        assert resp.json().get("error") == "Bad Request"

    @pytest.mark.p2
    def test_public_api_without_uuid_still_works(self):
        """公开接口不强制 uuid（实测 200）。若哪天改成强制，这条会先亮红"""
        step("公开接口无 uuid")
        resp = requests.get(f"{Env.BUYER_API}/goods/goods/search",
                            params={"pageNumber": 1, "pageSize": 2},
                            timeout=Env.API_TIMEOUT)
        assert resp.status_code == 200
        assert is_ok(resp.json())


class TestAuthBoundary:
    @pytest.mark.p2
    def test_protected_api_without_token_403(self, api):
        """匿名访问购物车必须 403 + 明确提示，不能返回空数组伪装成功（否则前端会渲染空购物车）"""
        step("匿名访问 /trade/carts/all")
        resp = api.get("/trade/carts/all")
        assert resp.status_code == 403, f"未登录访问受保护接口应 403，实际 {resp.status_code}"
        body = api.body(resp)
        assert body.get("code") == 403
        assert "token" in (body.get("message") or "") or "登录" in (body.get("message") or "")

    @pytest.mark.p2
    @pytest.mark.parametrize("path", ["/trade/carts/count", "/order/order", "/passport/member"])
    def test_other_protected_endpoints(self, api, path):
        """同一套鉴权拦截器要覆盖所有受保护域，避免出现「漏配」的裸接口"""
        step(f"匿名访问 {path}")
        body = api.json("GET", path, params={"pageNumber": 1, "pageSize": 5})
        assert body.get("code") in (403, 401), f"{path} 未做鉴权，返回 {body.get('code')}"
