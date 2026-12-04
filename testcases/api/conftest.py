# -*- coding: utf-8 -*-
"""接口层装置：只依赖 requests，不 import 任何 Appium / Page Object。

这样「机器上没有模拟器、没装 Appium」也能跑接口回归：
    python -m pytest testcases/api

两个 fixture 的职责边界：
    api        —— 匿名客户端，覆盖公开接口（商品 / 分类 / 热搜）
    api_authed —— 带 token 客户端；未注入 LILISHOP_TOKEN 时自动 skip，
                  避免把「没有凭据」误报成「接口坏了」
"""
import sys
from pathlib import Path

import pytest

BASE_DIR = Path(__file__).resolve().parents[2]
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from api.lilishop_client import LilishopClient  # noqa: E402
from settings import Account  # noqa: E402
from utils.logger import log  # noqa: E402


@pytest.fixture(scope="session")
def api() -> LilishopClient:
    """匿名客户端（公开接口）"""
    client = LilishopClient()
    log.info(f"匿名客户端就绪，uuid={client.uuid}")
    return client


@pytest.fixture(scope="session")
def api_authed() -> LilishopClient:
    """带 token 的客户端；未注入 LILISHOP_TOKEN 时相关用例自动 skip"""
    if not Account.TOKEN:
        pytest.skip("未提供 LILISHOP_TOKEN，跳过需要登录态的接口用例（见 README「登录态获取」）")
    return LilishopClient(token=Account.TOKEN)
