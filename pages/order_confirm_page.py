# -*- coding: utf-8 -*-
"""订单确认页（结算页）页面对象。

从购物车点「结算」进来，页面结构：
    收货地址 → 商品清单 → 配送方式 → 优惠券 → 金额小计 → 底部「提交订单」

说明：
    订单页的完整路由随版本变化（pages/order/orderSettle、pages/order/...），
    这里用 routes.ORDER 前缀匹配，不写死完整路径；
    页面是否就绪优先用**内容判据**（出现「提交订单」），路由只作为日志信息。
"""
import re
from typing import Optional

from selenium.common.exceptions import TimeoutException

from pages.base_page import BasePage
from pages.routes import ORDER
from utils.logger import log


class PayPasswordRequired(Exception):
    """提交订单后要求支付密码：自动化不硬闯支付环节，向上抛出让人工处理。

    注意：这里**不能**复用 selenium 的 TimeoutException（它继承 WebDriverException，
    会被 WebDriverWait 当成「继续等」而忽略，异常语义就丢了）。
    """


class OrderConfirmPage(BasePage):
    TITLE = ORDER
    CONFIRM_TEXTS = ("提交订单", "确认订单", "订单确认")
    ADDRESS_TEXTS = ("收货人", "收货地址", "配送至")
    MISSING_ADDRESS_TEXTS = ("请选择收货地址", "添加收货地址", "暂无收货地址")

    # ------------------------------------------------------------------ 就绪
    def wait_ready(self, timeout: float = None) -> "OrderConfirmPage":
        """等待进入订单确认页：优先内容判据，同时把当前路由记到日志"""
        try:
            title = self.wait_webview(self.TITLE, timeout=timeout)
            log.info(f"订单确认页路由: {title}")
        except TimeoutException:
            # 路由前缀变了也可能已经到页面，继续走内容判据；两步都失败才算没进去
            log.warning(f"未匹配到路由前缀 {self.TITLE}，改用内容判据")
        self.wait_text_any(self.CONFIRM_TEXTS, timeout=timeout or self.timeout)
        return self

    def is_ready(self, timeout: float = None) -> bool:
        def probe():
            page = self.page_text()
            return any(t in page for t in self.CONFIRM_TEXTS)
        return self.poll_bool(probe, timeout=timeout or self.timeout, interval=1)

    # ------------------------------------------------------------------ 内容
    def has_address(self) -> bool:
        """是否已有可用收货地址"""
        page = self.page_text()
        if any(t in page for t in self.MISSING_ADDRESS_TEXTS):
            return False
        return any(t in page for t in self.ADDRESS_TEXTS)

    def amount_text(self) -> str:
        """金额文本（取页面里第一处 ¥ 数字），仅用于日志与报告"""
        match = re.search(r"¥\s*([0-9]+(?:\.[0-9]+)?)", self.page_text())
        return match.group(0) if match else ""

    def goods_rows(self) -> int:
        """渲染出的商品行数（近似值）"""
        return self.count_contains("¥")

    # ------------------------------------------------------------------ 提交
    def submit(self, timeout: float = None) -> str:
        """点「提交订单」，返回命中的结果文案。

        订单页可能弹二次确认（「确认提交」），也可能要求支付密码：
            - 二次确认：自动点掉；
            - 支付密码：直接抛错，提示需要人工配置支付密码（自动化不该硬闯支付环节）。
        """
        self.to_webview()
        self.js_click_any(["提交订单"], contains=True, timeout=self.element_timeout)
        log.info("点击提交订单")

        def probe():
            page = self.page_text()
            if any(t in page for t in ("请输入支付密码", "支付密码", "输入密码")):
                raise PayPasswordRequired("提交订单后要求输入支付密码，需人工配置免密账号或手工支付")
            if any(t in page for t in ("确认提交", "确定提交")):
                self.js_click_any(["确认提交", "确定提交"], contains=True, timeout=5)
                return False
            for t in ("收银台", "支付方式", "去支付", "订单提交成功", "待付款", "支付成功"):
                if t in page:
                    return t
            return False

        return self.poll(probe, timeout=timeout or self.timeout,
                         message="提交订单后未出现支付页/结果页。可能原因：地址缺失、"
                                 "库存不足、或按钮被禁用（检查 logs/*_page.html）")
