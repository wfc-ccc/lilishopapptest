# -*- coding: utf-8 -*-
"""会员/登录域接口。

注意：
    演示环境 smsLogin 会校验图形验证码（错误凭据返回 80210），纯接口登录不可用，
    因此本模块目前只服务两类用例：① 登录参数校验的负向断言；② 鉴权边界的 403 断言。
"""
from __future__ import annotations


class MemberMixin:
    """登录与会员信息"""

    def sms_login(self, mobile: str, code: str) -> dict:
        return self.json("POST", "/passport/member/smsLogin",  # type: ignore[attr-defined]
                         data={"mobile": mobile, "code": code}, form=True)

    def member_info(self) -> dict:
        """当前登录会员信息（匿名 403）"""
        return self.json("GET", "/passport/member")  # type: ignore[attr-defined]
