# -*- coding: utf-8 -*-
"""uni-app 路由常量：WebView 窗口的 title 就是路由路径。

为什么单独一个文件：
    Page Object 之间会互相跳转（首页→搜索、搜索→详情），
    路由字符串写在各页面里会形成循环 import；集中在这里，谁都能 import。

注意：这些是**子串匹配**用的关键字，不是完整路由。
    详情页/订单页的完整路由随版本可能变化（pages/product/goods、pages/order/orderSettle...），
    所以只取稳定前缀，避免版本升级后整套页面对象失配。
"""
HOME = "pages/tabbar/home/index"
CATEGORY = "pages/tabbar/category/category"
CART = "pages/tabbar/cart/cartList"      # 实测是 cartList，不是 cart
MINE = "pages/tabbar/user/my"
SEARCH = "pages/navigation/search"
PRODUCT = "pages/product"                # 商品详情（前缀匹配）
ORDER = "pages/order"                    # 订单确认/结算（前缀匹配）
LOGIN = "pages/passport/login"            # 实测路由：pages/passport/login[N]
