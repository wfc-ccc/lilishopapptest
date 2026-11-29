# -*- coding: utf-8 -*-
"""统一日志：控制台 + 文件（按天切分）。

用例里直接用：
    from utils.logger import log, allure_step
    with allure_step("登录"):
        ...
"""
import logging
import sys
from contextlib import contextmanager
from datetime import datetime

from settings import LOG_DIR

_LOG_FILE = LOG_DIR / f"lilishop_{datetime.now():%Y%m%d}.log"

log = logging.getLogger("lilishop")
log.setLevel(logging.INFO)
log.propagate = False

if not log.handlers:
    fmt = logging.Formatter("%(asctime)s | %(levelname)-5s | %(message)s", "%H:%M:%S")

    sh = logging.StreamHandler(sys.stdout)
    sh.setFormatter(fmt)
    log.addHandler(sh)

    fh = logging.FileHandler(_LOG_FILE, encoding="utf-8")
    fh.setFormatter(fmt)
    log.addHandler(fh)


def step(title: str) -> None:
    """在日志里打一条醒目的步骤分隔，便于定位失败点"""
    log.info("")
    log.info(f"===== {title} =====")


@contextmanager
def allure_step(title: str, detail: str = ""):
    """日志步骤 + Allure 步骤二合一（Allure 未安装时自动降级为纯日志）。

    用 with 包裹用例里的操作块，报告里就能看到「登录 / 搜索 / 加购」这种业务步骤，
    而不是一堆没有语义的 WebDriverWait 调用。
    """
    step(title)
    if detail:
        log.info(detail)
    try:
        import allure  # 可选依赖，缺失时不影响用例执行
    except ImportError:
        yield
        return

    with allure.step(title):
        yield
