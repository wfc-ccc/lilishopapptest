# -*- coding: utf-8 -*-
"""BasePage：App 端所有 Page Object 的公共基类。

页面对象只负责「怎么操作」，不断言业务结果；断言全部留在 testcases。

===================================================================
定位优先级（改代码前先读这三条，是项目约定，也是踩坑换来的）
===================================================================
    1. accessibility_id（= 原生控件的 content-desc）——原生控件首选，
       跨版本最稳，且是 Android 无障碍标准属性；
    2. resource-id（By.ID）——uni-app 原生壳里的固定控件（tabTV / 隐私按钮）用它；
    3. XPath / 文本 —— **只在 WebView 内**兜底：uni-app 的 div/span 层级深、
       class 是编译后哈希，结构定位必然随版本失效，文本定位 + JS 点击才是稳的。

===================================================================
三条硬规则（混合栈特有，别再踩）
===================================================================
    1. 原生控件（tabTV、隐私弹窗按钮）只能在 NATIVE_APP 上下文里按 id 定位，
       切到 WEBVIEW 里拿 id 会直接报 invalid locator；
    2. window_handles 的 handle 会被复用（点「分类」后原首页 View 的 handle 直接变成分类页），
       所以**禁止缓存 handle**，每次按 route title 重新匹配；
    3. WebView 上下文内截图必超时 → 截图统一走 adb screencap（utils.adb_helper）。

===================================================================
等待规范（验收标准 4）
===================================================================
    本项目**禁止固定休眠**（原实现里的 13 处 sleep 已全部替换为显式等待）。所有等待都走
    self.poll（内部是 WebDriverWait，0.5s 轮询 + 超时抛错）。轮询条件写成函数，语义比
    固定休眠清楚得多，且模拟器慢的时候会自动多等几轮，而不是「睡够 4 秒就赌它渲染完了」。
"""
from __future__ import annotations

import json
import os
from typing import Callable, List, Optional, Sequence, Tuple

from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
    WebDriverException,
)
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from settings import Device
from utils.adb_helper import screenshot as adb_screenshot
from utils.logger import log

# WebDriverWait 轮询时需要忽略的异常：元素还没出现、页面正在重绘都属于「继续等」，
# 不该直接失败
_IGNORED = (NoSuchElementException, StaleElementReferenceException, WebDriverException)


class BasePage:
    # 页面级等待（WebView 渲染 / tab 切换）
    TIMEOUT = Device.PAGE_TIMEOUT
    # 元素级等待（按钮可点击 / 输入框出现）
    ELEMENT_TIMEOUT = Device.ELEMENT_TIMEOUT

    def __init__(self, driver):
        self.driver = driver
        self.timeout = self.TIMEOUT
        self.element_timeout = self.ELEMENT_TIMEOUT

    # ===================================================================== 等待内核
    def poll(self, probe: Callable[[], object], timeout: Optional[float] = None,
             message: str = "等待超时", interval: float = 0.5):
        """轮询直到 probe() 返回真值，超时抛 TimeoutException。

        这是全项目唯一的「等待」实现，替代所有 sleep 循环：
            self.poll(lambda: "提交订单" in self.page_text(), timeout=10,
                      message="订单确认页未出现")
        """
        try:
            return WebDriverWait(self.driver, timeout or self.timeout,
                                 poll_frequency=interval,
                                 ignored_exceptions=_IGNORED).until(lambda _: probe())
        except TimeoutException as e:
            raise TimeoutException(message) from e

    def poll_bool(self, probe: Callable[[], bool], timeout: Optional[float] = None,
                  interval: float = 0.5) -> bool:
        """轮询版布尔判断：超时返回 False 而不抛错（只用于「是否可见」这类软判断）"""
        try:
            return bool(WebDriverWait(self.driver, timeout or self.timeout,
                                      poll_frequency=interval,
                                      ignored_exceptions=_IGNORED).until(lambda _: probe()))
        except TimeoutException:
            return False

    # ===================================================================== 上下文
    def to_native(self) -> "BasePage":
        """切回原生上下文（任何原生操作前必须调用）"""
        try:
            if self.driver.current_context != Device.NATIVE:
                self.driver.switch_to.context(Device.NATIVE)
        except WebDriverException:
            pass
        return self

    def has_webview(self) -> bool:
        """是否存在 uni-app 的 WebView 上下文"""
        try:
            return Device.WEBVIEW in self.driver.contexts
        except WebDriverException:
            return False

    def webview_titles(self) -> List[Tuple[str, str]]:
        """返回所有 WebView 的 (handle, title)，title 形如 pages/tabbar/home/index[1]。

        ⚠️ 必须恢复调用前的窗口：
            这个方法要遍历所有 window_handles 才能拿到 title 列表，
            遍历完 driver 的「当前窗口」会停在最后一个 handle（往往是 "View" 空白页），
            之后所有 page_text/page_source 都会读到错误页面 —— 表现为「断言跑在别的页面上」，
            是混合栈最容易出现的假失败来源。
        """
        if not self.has_webview():
            return []
        try:
            prev_window = self.driver.current_window_handle
        except WebDriverException:
            prev_window = None
        try:
            self.driver.switch_to.context(Device.WEBVIEW)
        except WebDriverException:
            return []

        pairs: List[Tuple[str, str]] = []
        for handle in self.driver.window_handles:
            try:
                self.driver.switch_to.window(handle)
                pairs.append((handle, self.driver.title or ""))
            except WebDriverException:
                continue

        if prev_window:
            try:
                self.driver.switch_to.window(prev_window)
            except WebDriverException:
                pass
        return pairs

    def to_webview(self, title_keyword: Optional[str] = None,
                   index: Optional[int] = None) -> str:
        """切到目标 WebView 并返回其 title（严格匹配，找不到就抛错）。

        为什么不兜底切「最新页面」：
            uni-app 的 WebView 池按槽位复用（搜索页 navigateTo 会顶掉购物车的 [3] 槽），
            找不到目标就退到别的页面，断言会在错误页面上执行 → 假绿 / 误导性失败。
            本项目宁可失败得明明白白，也不要一个漂亮的假绿。
        """
        pairs = self.webview_titles()
        if not pairs:
            raise TimeoutException("未发现可用 WebView，App 可能还在启动或页面未渲染")

        strict = title_keyword is not None or index is not None
        target: Optional[Tuple[str, str]] = None
        if title_keyword:
            for handle, title in pairs:
                if title_keyword in title:
                    target = (handle, title)
                    break
        elif index is not None:
            for handle, title in pairs:
                if f"[{index}]" in title:
                    target = (handle, title)
                    break

        if target is None:
            if strict:
                raise TimeoutException(
                    f"未找到匹配的 WebView: keyword={title_keyword} index={index}，"
                    f"现有 {[t for _, t in pairs]}")
            # 未指定目标才兜底：取最新的 uni-app 路由页（window_handles 最新在前）
            pages = [(h, t) for h, t in pairs if t.startswith("pages/")]
            target = (pages or pairs)[0]

        self.driver.switch_to.window(target[0])
        log.info(f"切到 WebView: {target[1]}")
        return target[1]

    def wait_webview(self, title_keyword: Optional[str] = None, index: Optional[int] = None,
                     timeout: Optional[float] = None) -> str:
        """等待目标 WebView 出现并切过去（严格匹配，不会退到错误页面）"""
        def probe():
            try:
                return self.to_webview(title_keyword, index)
            except TimeoutException:
                return False
        return self.poll(probe, timeout=timeout,
                         message=f"等待 WebView 超时: keyword={title_keyword} index={index}")

    def current_path(self) -> str:
        """当前 WebView 的 uni-app 路由（失败返回空串，仅用于日志/诊断）"""
        try:
            return self.driver.title or ""
        except WebDriverException:
            return ""

    # ===================================================================== 原生操作
    def dismiss_privacy(self, timeout: Optional[float] = None) -> bool:
        """首次启动的隐私协议弹窗是**原生**控件，不点掉页面根本不加载。

        定位说明：resource-id（项目内固定，实测确认），文本会随版本变，所以不用文本。
        """
        self.to_native()
        found = self.poll_bool(
            lambda: bool(self.driver.find_elements(By.ID, Device.PRIVACY_BTN_ID)),
            timeout=timeout or 8)
        if not found:
            return False
        try:
            # 优先级 2：resource-id
            self.driver.find_element(By.ID, Device.PRIVACY_BTN_ID).click()
            log.info("已处理隐私协议弹窗")
            return True
        except WebDriverException as e:
            log.warning(f"隐私弹窗点击失败: {e}")
            return False

    def tab_elements(self):
        """底部 tab（原生 UICollectionView 里的 tabTV），必须先在 NATIVE 上下文"""
        self.to_native()
        return self.driver.find_elements(By.ID, Device.TAB_ID)

    def tab_names(self) -> List[str]:
        return [(e.text or "").strip() for e in self.tab_elements() if (e.text or "").strip()]

    def has_tabbar(self, timeout: float = 5) -> bool:
        """当前是否停在 tabbar 页（搜索页/详情页会盖住原生 tabbar，这时点不到 tab）"""
        return self.poll_bool(lambda: bool(self.tab_elements()), timeout=timeout, interval=1)

    def ensure_tabbar(self, max_back: int = 3) -> bool:
        """确保回到 tabbar 页：tabTV 不可见就 back，最多 max_back 次"""
        if self.has_tabbar():
            return True
        self.to_native()
        for i in range(max_back):
            try:
                self.driver.back()
                log.info(f"back 退回 tabbar（第 {i + 1} 次）")
            except WebDriverException:
                return False
            if self.has_tabbar():
                return True
        return self.has_tabbar()

    def tap_tab(self, name: str):
        """点底部原生 tab。

        定位说明：resource-id=tabTV 拿到 4 个按钮，再用 text 精确匹配（文案稳定）。
        """
        self.to_native()
        if not self.has_tabbar():
            raise TimeoutException(f"tabbar 不可见，无法点击「{name}」（当前被非 tabbar 页面覆盖）")
        for el in self.tab_elements():
            if (el.text or "").strip() == name:
                el.click()
                log.info(f"点击 tab: {name}")
                return
        raise NoSuchElementException(f"底部 tab 未找到: {name}，当前 {self.tab_names()}")

    def current_tab(self) -> str:
        """当前选中的 tab（uni-app 用 selected 属性标记）"""
        for el in self.tab_elements():
            if (el.get_attribute("selected") or "").lower() == "true":
                return (el.text or "").strip()
        return ""

    def current_package(self) -> str:
        """当前前台包名（判断 App 是否被系统弹窗/其他应用盖住）"""
        try:
            return self.driver.current_package or ""
        except WebDriverException:
            return ""

    def current_activity(self) -> str:
        try:
            return self.driver.current_activity or ""
        except WebDriverException:
            return ""

    def restart_app(self, timeout: Optional[float] = None) -> None:
        """冷启动 App 并回到可用状态（tabbar 出现 + 隐私弹窗处理）。

        用途：WebView 槽位被 navigateTo 页面抢走后，tab 页可能一直白屏；
        重启是最干净的恢复手段，比在页面里做各种兜底猜测更可靠。
        """
        log.info("重启 App（恢复干净的初始状态）")
        try:
            self.driver.terminate_app(Device.APP_PACKAGE)
            self.driver.activate_app(Device.APP_PACKAGE)
        except WebDriverException as e:
            log.warning(f"terminate/activate 失败，改用 adb 重启: {e}")
            from utils import adb_helper
            adb_helper.app_stop()
            adb_helper.app_start()
        self.dismiss_privacy()
        self.poll_bool(lambda: bool(self.tab_elements()), timeout=timeout or 20, interval=1)

    # ===================================================================== WebView 内容
    def page_source(self) -> str:
        return self.driver.page_source or ""

    def html_size(self) -> int:
        """DOM 体积：空骨架约 8KB，真实首页 160KB+，是判断「渲染完成」最省事的判据"""
        return len(self.page_source())

    def page_text(self) -> str:
        """整页可见文本（断言与「是否加载完成」的主要依据）。

        注意：uni-app 首页/活动页 body.text 可能只有轮播文案，主体在滚动区外取不到，
        所以再加 innerText 兜底。
        """
        try:
            text = self.driver.find_element(By.TAG_NAME, "body").text
            if text and text.strip():
                return text
        except WebDriverException:
            pass
        try:
            return self.driver.execute_script("return document.body.innerText") or ""
        except WebDriverException:
            return ""

    def has_text(self, text: str, timeout: Optional[float] = None) -> bool:
        return self.poll_bool(lambda: text in self.page_text(), timeout=timeout)

    def wait_text(self, text: str, timeout: Optional[float] = None) -> bool:
        """等待文本出现，超时抛错（比 wait_text 返回 bool 更适合做前置条件）"""
        return bool(self.poll(lambda: text in self.page_text(), timeout=timeout,
                              message=f"页面未出现文本: {text}"))

    def wait_text_gone(self, text: str, timeout: Optional[float] = None) -> bool:
        return self.poll_bool(lambda: text not in self.page_text(), timeout=timeout)

    def wait_text_any(self, texts: Sequence[str], timeout: Optional[float] = None) -> str:
        """等待任意一个文本出现，返回命中的那个"""
        def probe():
            page = self.page_text()
            for t in texts:
                if t in page:
                    return t
            return False
        return self.poll(probe, timeout=timeout, message=f"以下文本都没出现: {list(texts)}")

    # ------------------------------------------------------------------ JS 点击内核
    def js_click_text(self, text: str) -> bool:
        """用 JS 点「文本完全等于 text」的可见叶节点。

        uni-app 的点击事件绑在父级 view 上，WebDriver 直接 click 子文本节点经常点不动，
        用 JS 的 click()（原生事件会冒泡到父级）最稳。

        ⚠️ 中文**不能**作为 execute_script 的参数传入（实测 arguments[0] 会变乱码，
        匹配恒为 0），必须用 json.dumps 内联进脚本文本。
        """
        literal = json.dumps(text, ensure_ascii=False)
        script = """
            var target = %s;
            var els = Array.from(document.querySelectorAll('*')).filter(function(e){
                return e.children.length === 0
                    && (e.innerText || '').trim() === target
                    && e.offsetParent !== null;
            });
            if (els.length) { els[0].click(); return true; }
            return false;
        """ % literal
        try:
            return bool(self.driver.execute_script(script))
        except WebDriverException:
            return False

    def js_click_contains(self, text: str) -> bool:
        """点「文本包含 text」的最内层可见节点（按钮带数字/单位时用，如「加入购物车(2)」）"""
        literal = json.dumps(text, ensure_ascii=False)
        script = """
            var target = %s;
            var els = Array.from(document.querySelectorAll('*')).filter(function(e){
                return e.children.length === 0
                    && (e.innerText || '').indexOf(target) >= 0
                    && e.offsetParent !== null;
            });
            if (els.length) { els[0].click(); return true; }
            return false;
        """ % literal
        try:
            return bool(self.driver.execute_script(script))
        except WebDriverException:
            return False

    def js_click_any(self, texts: Sequence[str], timeout: Optional[float] = None,
                     contains: bool = False) -> str:
        """依次尝试多个候选文本，命中就点，返回命中的文本。

        用途：同一个按钮在不同版本/不同场景下文案不同（「登录」「登录/注册」「立即登录」），
        把候选文案集中写在一处，用例里不用写 try/except 链。
        """
        def probe():
            for t in texts:
                ok = self.js_click_contains(t) if contains else self.js_click_text(t)
                if ok:
                    return t
            return False
        return self.poll(probe, timeout=timeout or self.element_timeout,
                         message=f"以下文案都点不到: {list(texts)}")

    def js_click_css(self, selector: str, index: int = 0) -> bool:
        """按 CSS 选择器点第 index 个可见元素（**WebView 结构兜底用**）。

        使用限制（写在这里是为了让后来的人别滥用）：
            uni-app 的 class 名在模板里是字面量（不会像 CSS Modules 那样哈希成随机串），
            所以 `[class*="sku"]` 这类选择器能用；但 DOM 层级一旦改版就会失效，
            因此只作为「文本定位不到时」的第二选择，参数里必须写清楚原因。
        """
        literal = json.dumps(selector, ensure_ascii=False)
        script = """
            var sel = %s, idx = %d;
            var els = Array.from(document.querySelectorAll(sel))
                .filter(function(e){ return e.offsetParent !== null; });
            if (els.length > idx) { els[idx].click(); return true; }
            return false;
        """ % (literal, index)
        try:
            return bool(self.driver.execute_script(script))
        except WebDriverException:
            return False

    def js_texts(self, selector: str, limit: int = 50) -> List[str]:
        """读取选择器命中的可见元素文本（结构优先，比整页文本拆分稳）。

        为什么需要它：
            分类页/搜索页里「同类元素」有固定 class（f-item / t-item / wes），
            用整页 innerText 拆分会把页头标题、输入框 placeholder 混进来——
            placeholder 与热搜词同名时，按文本点击会点到输入框，表现为「点了没反应」。
        """
        literal = json.dumps(selector, ensure_ascii=False)
        script = """
            var els = Array.from(document.querySelectorAll(%s))
                .filter(function(e){ return e.offsetParent !== null; })
                .slice(0, %d);
            return els.map(function(e){ return (e.innerText || '').trim(); })
                       .filter(function(t){ return t.length > 0; });
        """ % (literal, limit)
        try:
            return self.driver.execute_script(script) or []
        except WebDriverException:
            return []

    def js_click_css_text(self, selector: str, text: str) -> bool:
        """在指定选择器的元素里按文本点击（先精确匹配，再包含匹配）。

        与 js_click_text 的区别：后者全页扫描，容易被同名的 placeholder/标题抢走。
        中文必须内联进脚本（arguments 传参会乱码，见 js_click_text 的说明）。
        """
        sel = json.dumps(selector, ensure_ascii=False)
        target = json.dumps(text, ensure_ascii=False)
        script = """
            var els = Array.from(document.querySelectorAll(%s))
                .filter(function(e){ return e.offsetParent !== null; });
            var exact = els.filter(function(e){ return (e.innerText || '').trim() === %s; });
            var fuzzy = els.filter(function(e){ return (e.innerText || '').indexOf(%s) >= 0; });
            var el = exact[0] || fuzzy[0];
            if (!el) return false;
            el.click(); return true;
        """ % (sel, target, target)
        try:
            return bool(self.driver.execute_script(script))
        except WebDriverException:
            return False

    def click_first_price_card(self) -> bool:
        """点当前 WebView 里第一个「带价格文本」的商品卡片（成功返回 True）。

        实现思路：找最内层的价格文本节点（含 ¥），向上 3 层找到卡片容器再点。
        为什么不用 class 定位卡片：
            uni-app 卡片层级是 goods-item > content > ...，多套一层就点空；
            从价格文本向上找容器，对结构变化的容忍度明显更高。
        """
        script = """
            var price = Array.from(document.querySelectorAll('*')).filter(function(e){
                return e.children.length === 0
                    && (e.innerText || '').indexOf('¥') >= 0
                    && e.offsetParent !== null;
            })[0];
            if (!price) return false;
            var node = price;
            for (var i = 0; i < 3 && node.parentElement; i++) { node = node.parentElement; }
            node.click();
            return true;
        """
        try:
            return bool(self.driver.execute_script(script))
        except WebDriverException:
            return False

    def tap_text(self, text: str, timeout: Optional[float] = None) -> None:
        """按可见文本点击（JS 优先，XPath 兜底）。

        定位说明：WebView 内文本定位属优先级 3，仅在无法使用 id 时使用；
        兜底的 XPath 只匹配文本完全相等的叶节点，避免点到容器。
        """
        def probe():
            if self.js_click_text(text):
                return True
            try:
                els = self.driver.find_elements(
                    By.XPATH, f"//*[normalize-space(text())='{text}']")
            except WebDriverException:
                return False
            for el in els:
                try:
                    if el.is_displayed() and el.size["height"] > 0:
                        el.click()
                        return True
                except WebDriverException:
                    continue
            return False
        self.poll(probe, timeout=timeout or self.element_timeout,
                  message=f"WebView 中未找到可点击文本: {text}")
        log.info(f"点击文本: {text}")

    # ------------------------------------------------------------------ 输入
    def inputs(self) -> list:
        """页面上所有 input（uni-app 的 u-input 最终会渲染成真实 input 元素）

        注意：登录页会同时渲染「短信登录」和「帐号密码登录」两套表单，
        未激活那套的 input 是隐藏的，所以填值一律走 visible_inputs()。
        """
        try:
            return self.driver.find_elements(By.TAG_NAME, "input")
        except WebDriverException:
            return []

    def visible_inputs(self) -> list:
        """当前可见的输入框（按 DOM 顺序，登录页通常是 [手机号, 验证码]）"""
        return [e for e in self.inputs() if self._is_displayed(e)]

    @staticmethod
    def _is_displayed(element) -> bool:
        try:
            return bool(element.is_displayed())
        except WebDriverException:
            return False

    def fill_input(self, index: int, value: str, timeout: Optional[float] = None) -> None:
        """给第 index 个**可见**输入框填值（先点、再清空、再输入，模拟真实操作）。"""
        def probe():
            els = self.visible_inputs()
            return els if len(els) > index else False
        el = self.poll(probe, timeout=timeout or self.element_timeout,
                       message=f"页面没有第 {index + 1} 个可见输入框"
                               f"（共 {len(self.inputs())} 个 input / {len(self.visible_inputs())} 个可见）")
        el = el[index]
        el.click()
        el.clear()
        el.send_keys(value)
        log.info(f"输入框[{index}] <- {value}")

    def fill_by_placeholder(self, placeholder: str, value: str,
                            timeout: Optional[float] = None) -> None:
        """按 placeholder 定位输入框（搜索框这类只有一个输入框的场景最省事）"""
        def probe():
            els = self.driver.find_elements(
                By.XPATH, f"//input[contains(@placeholder,'{placeholder}')]")
            els = [e for e in els if self._is_displayed(e)]
            return els[0] if els else False
        el = self.poll(probe, timeout=timeout or self.element_timeout,
                       message=f"未找到 placeholder 含「{placeholder}」的输入框")
        el.click()
        el.clear()
        el.send_keys(value)
        log.info(f"输入 {placeholder} -> {value}")

    def enter(self, element) -> None:
        """在指定输入框上回车（搜索页没有搜索按钮，回车是唯一提交方式）"""
        from selenium.webdriver.common.keys import Keys
        element.click()
        element.send_keys(Keys.ENTER)
        log.info("回车提交")

    # ------------------------------------------------------------------ 结构探测
    def count_xpath(self, xpath: str) -> int:
        try:
            return len(self.driver.find_elements(By.XPATH, xpath))
        except WebDriverException:
            return 0

    def count_contains(self, text: str) -> int:
        """DOM 里包含 text 的节点数量（不依赖 innerText，虚拟列表也能数到）"""
        literal = json.dumps(text, ensure_ascii=False)
        script = """
            var target = %s;
            return Array.from(document.querySelectorAll('*'))
                .filter(function(e){ return (e.innerText || '').indexOf(target) >= 0; }).length;
        """ % literal
        try:
            return int(self.driver.execute_script(script) or 0)
        except WebDriverException:
            return 0

    def scroll_down(self, times: int = 1) -> None:
        """向下滚动（uni-app 商品列表是虚拟滚动，需要滚动才会渲染后续卡片）"""
        try:
            for _ in range(times):
                self.driver.execute_script("window.scrollBy(0, window.innerHeight * 0.8)")
        except WebDriverException:
            pass

    # ===================================================================== 取证
    def screenshot(self, name: str):
        """整屏截图：走 adb screencap（WebView 上下文内 driver.get_screenshot_as_png 会超时）"""
        return adb_screenshot(name)

    def dump_page_source(self, path: str) -> str:
        """把当前 WebView 的 DOM 落盘，失败时用来事后校准定位"""
        html = self.page_source()
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        return path

    def dump_webview_meta(self) -> str:
        """把上下文/handle/title 打成一行 JSON，贴进报告最容易定位混合栈问题"""
        try:
            return json.dumps({
                "context": self.driver.current_context,
                "contexts": self.driver.contexts,
                "titles": [t for _, t in self.webview_titles()],
            }, ensure_ascii=False)
        except WebDriverException as e:
            return f"无法读取上下文: {e}"


# 兼容旧 import（历史代码里 from pages.base_page import LilishopApp）
LilishopApp = BasePage
