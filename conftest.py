# -*- coding: utf-8 -*-
"""根级装置：只保留与「测试类型无关」的引导逻辑。

为什么根 conftest 这么薄：
    以前 driver / app / api 三类 fixture 全堆在根目录，结果跑纯接口用例也要
    import selenium 与 Appium——机器上少装一个包，连 `-m api` 都收集不了。
    现在按层拆开：
        testcases/ui/conftest.py   —— 只依赖 Appium / selenium（driver、页面、登录态、取证）
        testcases/api/conftest.py  —— 只依赖 requests（api、api_authed）
    根目录只做 sys.path 引导与运行信息，跑哪一层就只加载哪一层的依赖。

注意：pytest 的 conftest 是按「被收集到的目录」加载的，`-m api` 仍会收集 ui 目录，
     从而 import selenium。只跑接口层请用路径：python -m pytest testcases/api。
"""
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def pytest_sessionstart(session):
    from settings import Account, Env
    from utils.logger import log

    log.info("=" * 64)
    log.info(f"用例根目录: {BASE_DIR}")
    log.info(f"接口地址  : {Env.BUYER_API}")
    log.info(f"登录态    : {'已注入 token' if Account.TOKEN else '未注入（鉴权域接口用例将 skip）'}")
    log.info("=" * 64)
