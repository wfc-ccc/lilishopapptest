# -*- coding: utf-8 -*-
"""交易主链路：登录 → 选商品 → 详情 → 选 SKU → 加入购物车 → 购物车 → 结算 → 提交订单。

用例拆分原则：
    - 每条用例都自带完整前置（登录、加购），可单独重跑，不依赖上一条的执行结果；
    - smoke 只覆盖到「加购成功 + 购物车可见」，结算/下单放 regression，
      因为下单会在演示环境产生真实订单数据，不适合每次提交都跑。

入口选择：
    默认走分类页（settings.Trade.ENTRY=category），因为 App 搜索结果页列表空白（BUG-006）；
    缺陷修复后设 LILISHOP_TRADE_ENTRY=search 即可切到搜索入口，代码不用改。
"""
import pytest

from pages.cart_page import CartPage
from pages.goods_detail_page import GoodsDetailPage
from pages.order_confirm_page import OrderConfirmPage, PayPasswordRequired
from settings import Trade
from utils.logger import allure_step

pytestmark = [pytest.mark.ui, pytest.mark.trade]


def _ensure_cart_has_goods(app) -> None:
    """公共前置：确保购物车里至少有一件商品。

    做成模块内函数而不是 fixture：
        它包含「打开详情 → 选规格 → 加购 → 回购物车」的多步业务动作，
        放在用例里能直接在报告/日志看到每一步，定位比黑盒 fixture 快。
    """
    detail = GoodsDetailPage(app.driver).open()
    assert detail.detail_loaded(), "商品详情页未渲染出加购按钮（可能是入口点错或白屏）"
    detail.add_to_cart()
    cart = CartPage(app.driver).open()
    assert cart.wait_goods(), "加购后购物车没有商品"


@pytest.mark.smoke
@pytest.mark.needs_login
class TestAddToCart:
    def test_add_to_cart_then_visible_in_cart(self, app, logged_in):
        """P0：加购成功，购物车里能看到商品（价格符号是列表渲染的最小证据）"""
        with allure_step("详情 → 选 SKU → 加入购物车"):
            _ensure_cart_has_goods(app)
        with allure_step("购物车校验"):
            cart = CartPage(app.driver).open()
            assert cart.has_goods(), "购物车没有渲染出任何商品价格"
            assert not cart.need_login(), "购物车仍在要求登录，登录态没有生效"
            assert cart.goods_count() >= 1, f"商品行数为 0，DOM: {cart.html_size()} 字节"

    def test_cart_goods_amount_is_visible(self, app, logged_in):
        """P1：购物车合计金额必须可见（有商品但没金额，结算链路必然断）"""
        with allure_step("加购并读取合计"):
            _ensure_cart_has_goods(app)
            cart = CartPage(app.driver).open()
            amount = cart.total_amount()
            assert "¥" in cart.page_source(), "购物车 DOM 里没有价格"
            assert amount or "合计" in cart.page_text(), \
                f"购物车没有合计金额文案，页面文本: {cart.page_text()[:150]!r}"


@pytest.mark.regression
@pytest.mark.needs_login
class TestCheckout:
    def test_cart_settle_opens_order_confirm(self, app, logged_in):
        """P1：购物车结算 → 订单确认页（必须出现「提交订单」且已有收货地址）"""
        with allure_step("准备购物车商品"):
            _ensure_cart_has_goods(app)
        with allure_step("购物车 → 结算"):
            cart = CartPage(app.driver).open()
            cart.select_all()
            cart.settle()
        with allure_step("订单确认页校验"):
            confirm = OrderConfirmPage(app.driver)
            confirm.wait_ready()
            assert confirm.is_ready(), "订单确认页没有出现「提交订单」"
            assert confirm.has_address(), \
                f"订单确认页没有可用收货地址（需先在 App 内添加地址），页面文本: {confirm.page_text()[:200]!r}"

    @pytest.mark.skipif(not Trade.ALLOW_SUBMIT,
                        reason="LILISHOP_ALLOW_SUBMIT=false：跳过真实下单（避免污染演示环境订单）")
    def test_submit_order(self, app, logged_in):
        """P1：提交订单 → 进入支付/结果页。

        说明：本用例会在演示环境生成一条待付款订单（默认允许，可用
        LILISHOP_ALLOW_SUBMIT=0 关闭）。支付密码环节不硬闯，直接抛出可读错误。
        """
        with allure_step("准备购物车商品"):
            _ensure_cart_has_goods(app)
        with allure_step("结算并提交订单"):
            CartPage(app.driver).open().settle()
            confirm = OrderConfirmPage(app.driver).wait_ready()
            assert confirm.has_address(), "没有收货地址，无法提交订单"
            try:
                result = confirm.submit()
            except PayPasswordRequired as e:
                pytest.skip(f"环境要求支付密码，人工处理后才能验证下单: {e}")
        with allure_step("下单结果"):
            assert result, "提交订单后没有拿到任何结果文案"
            assert any(t in result for t in ("收银台", "支付", "订单提交成功", "待付款")), \
                f"下单后页面状态异常: {result}"
