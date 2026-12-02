# lilishop 商城 App 端自动化测试

基于 Appium + pytest 的 Android 端 UI 自动化项目，被测对象为 lilishop-uniapp 开源的 B2B2C 商城 App（v4.5.4，包名 `cn.lili.lilishop`）。测试范围仅限 Android App，不包含 H5 与微信小程序。

## 一、项目概况

| 项 | 内容 |
|---|---|
| 设备环境 | Android Studio AVD（API 30 / x86），APK 通过 `adb install` 部署，不使用真机 |
| 技术栈 | Python 3.10、pytest、Appium-Python-Client 6.x、UiAutomator2、Allure |
| 用例规模 | 130 条，其中 App UI 24 条、接口回归 106 条 |
| UI 分层 | `smoke` / `regression` / `trade` 三级 marker |
| 实测结果 | 接口：97 passed / 4 skipped / 5 xfailed（42.4s，0 failed）；UI `-m smoke`：14 passed / 4 skipped / 0 failed（8m26s，上一轮 AVD 实测，本次检测未复跑） |
| 缺陷产出 | P1 四条、P2 六条、观察项十条 |

UI 侧的 4 条 skip 由登录环节导致：短信登录点击「获取验证码」后触发滑动拼图人机校验，无法自动化通过。`LoginPage` 抛出自定义 `LoginError`，由 fixture 转为 `pytest.skip` 并注明原因，避免环境限制被误报为用例失败。

## 二、架构分层

```
配置层  settings.py + data/*.yaml      环境变量 > YAML > 默认值
驱动层  driver_util.py                 caps 构建、AVD 启动、APK 安装、会话生命周期
公共层  pages/base_page.py、conftest.py 等待封装、上下文切换、fixture、失败取证
页面层  pages/*_page.py                Page Object，仅封装操作与判据
用例层  testcases/*.py                 断言集中于此，marker 分层与 parametrize 数据驱动
接口层  api/base.py + 四个域 Mixin      transport 与业务域分离，lilishop_client.py 作门面
```

主要设计约束：

- driver 为 session 级，整个测试周期只初始化一次，避免重复冷启动。
- `no_reset=True` 保持登录态，复用已有会话。
- Page Object 只返回布尔判据（如 `is_rendered()`），断言统一写在 testcases。
- 每条 UI 用例前由 autouse fixture 复位至首页，用例可独立、乱序执行。
- 未引入 `pytest-xdist`：单设备单会话，并行会争用同一台模拟器。

## 三、关键技术点

**1. WebView 槽位复用**

uni-app 页面复用 WebView 槽位，`pages/navigation/search[3]` 会占用原购物车的 `[3]`。仅缓存 `window_handles` 会导致断言运行在错误页面且仍可通过。处理方式为每条用例复位、tab 页按目标路由严格匹配，匹配不到时重启 App，不做兜底。

**2. `webview_titles()` 未恢复窗口**

原实现遍历 `window_handles` 读取 title 后未恢复 `current_window_handle`，driver 停留在最后一个空白 handle，后续 `page_text()` 读取错误页面，表现为「在我的页面找不到登录按钮」。修复方式为方法内保存并恢复当前窗口句柄。

**3. `execute_script` 中文参数乱码**

`arguments[0]` 传递中文在 WebView 桥接层丢失编码，匹配恒为 0。统一使用 `json.dumps(text, ensure_ascii=False)` 将文本内联至脚本。

**4. 等待策略**

全项目无 `time.sleep`，统一由 `BasePage.poll()` 封装 `WebDriverWait`（0.5s 轮询，仅忽略 `WebDriverException`）；隐式等待设为 0；等待判据取业务可观测状态——搜索结果页以顶部「综合排序」渲染为准，首页以 DOM 体积超过 20000 字节为准。失败取证使用 `adb screencap`（WebView 上下文内 Appium 截图会超时），仅在 `report.failed` 时触发，同时 dump `page_source` 与上下文快照。

## 四、定位核查

使用 Appium Inspector（v2026.11.6）连接本机 Appium 4.0.1 与会话进行逐项核对，结果如下：

| 元素 | 层级 | 定位方式 | 说明 |
|---|---|---|---|
| 底部 tab | 原生 | `cn.lili.lilishop:id/tabTV` + text（首页/分类/购物车/我的），图标 `tabIV` | resource-id 与 text 组合，无需 XPath |
| 隐私弹窗确认 | 原生 | `cn.lili.lilishop:id/btn_custom_privacy_sure` | 已同意后节点不存在，先判断存在再点击 |
| 首页搜索入口 | WebView | 活动期首页 `.u-search`、`input` 命中均为 0 | 不可用，改由分类页进入 |
| 分类页搜索入口 | WebView | `.u-search.nav-search` | 内部 input 为 disabled 占位框，仅负责路由跳转 |
| 搜索页输入框 | WebView | `input[type=search].uni-input-input`（maxlength=140，全页唯一） | 无 id 与 content-desc，退至 CSS；页面无搜索按钮，回车提交 |
| 结果页判据 | WebView | 文本包含「综合排序 / 销量 / 价格 / 筛选」 | 按结构判断，不统计商品数（受 BUG-006 影响） |

结构性结论：`contexts` 仅 `NATIVE_APP` 与 `WEBVIEW_cn.lili.lilishop` 两个值；进入 WebView 后同一 context 下存在 4–5 个 window handle，空槽 DOM 约 8.8KB、`innerText` 为空。活动期首页为整页替换，搜索组件未挂载，因此首页搜索入口无法通过滚动或重试解决。

## 五、缺陷发现

BUG-006（搜索结果页列表空白）通过同一关键词的双通道比对确认：

| 通道 | 结果 |
|---|---|
| 接口 `GET /goods/goods/search?keyword=手机` | `total=979`，返回「老王手机」「小王手机」等样本 |
| App 搜索页（回车与点击热搜词两种方式） | DOM 内无任何 `¥` 节点，`page_source` 停留在 108KB，仅排序栏渲染 |

接口有数据而 App 未渲染，定位为前端取数或渲染问题。该缺陷固化为 `testcases/test_search.py::TestSearch::test_search_result_has_goods`，标记 `xfail(strict=False)`，修复后转为 XPASS。

BUG-001（分页重复）固化为 `testcases/test_api_goods.py::TestGoodsSearch::test_pagination_no_duplicate`。推测原因为 ES 按 `_score` 排序，同分商品分页游标漂移，建议追加 `goodsId` 作为稳定排序键。

## 六、配置与设备模式

优先级为环境变量 > `data/app.yaml` > `settings.py` 默认值，`_val()` 保证类型不变。配置仅保留 `settings.py` 一个入口，历史 `config.py` 已删除，避免本地与流水线读取不同配置。

```yaml
device:
  avd_name: Lilishop_API30
  udid: emulator-5554
  appium_url: "http://127.0.0.1:4723"
  apk_path: "D:\\Android\\apk\\lilishop\\lilishop.apk"
account:
  mobile: "13011111111"
  sms_code: "111111"
trade:
  entry: category                 # category / search
```

设备支持两种启动方式：未设置 `LILISHOP_UDID` 时通过 `appium:avd=<AVD 名称>` 由 Appium 自动拉起模拟器；设置后以 `appium:udid` 直连已启动设备。`appium:avd` 必须填写 AVD 名称，填写序列号会报 `avd not found`。

## 七、CI

`.github/workflows/app-e2e.yml` 使用 self-hosted runner，托管 runner 无可持续的硬件加速 AVD。流程为：环境自检 → 启动 AVD 并等待 `sys.boot_completed=1` → `adb install` → 启动 Appium（附 `--allow-insecure uiautomator2:chromedriver_autodownload`）→ 执行 `pytest -m smoke` → 上传 `reports/`、`screenshots/`、`logs/` → 按进程名清理 Appium 进程。

## 八、已知限制

- 短信登录受滑动拼图人机校验阻断，当前以 skip 处理。后续可选人工登录一次并复用会话，或由测试环境对自动化账号关闭校验。
- BUG-006 未修复，交易链路默认经分类页入口（`trade.entry: category`），修复后通过环境变量切回搜索入口即可，无需改代码。
- 模拟器为 x86 架构与软件渲染，性能数据仅用于同设备前后对比，不作为线上指标。
- 后续计划：补齐路由覆盖清单（当前 8 个核心路由）、补充优惠券与地址管理等二级链路、以 `pytest-repeat` 跑 10 轮评估 flaky 率。

## 九、本地运行

```powershell
# 0) 先装依赖：conftest.py 会 import BasePage → selenium，缺 selenium 时连 -m api 都收集不了
python -m pip install -r requirements.txt
# 1) Android Studio 创建 AVD：API 30 / x86 (Google APIs)，命名为 Lilishop_API30
#    APK 仅含 arm64-v8a、armeabi-v7a、x86；纯 64 位 API33 镜像会报 INSTALL_FAILED_NO_MATCHING_ABIS
# 2) 获取包名与启动 Activity
& "D:\Android\Sdk\build-tools\36.0.0\aapt2.exe" dump badging "D:\Android\apk\lilishop\lilishop.apk"
# 3) 启动设备并安装 APK（路径含空格需加引号；UPDATE_INCOMPATIBLE 时先 uninstall 再安装）
Set-Location 'D:\Program Files\pythen12\tode\lilishopapptest'
python driver_util.py ensure-device
python driver_util.py install-apk
# 4) 启动 Appium
& "D:\Android\npm\appium.cmd" server --port 4723 --allow-insecure "uiautomator2:chromedriver_autodownload"
# 5) 执行用例
.\run_tests.ps1 -Scope smoke        # 可选 regression / api / all
python -m pytest -m smoke --alluredir=reports/allure-results --html=reports/smoke_report.html --self-contained-html
# 6) 元素复核使用 Appium Inspector，需先确认无 pytest 会话占用设备
#    Remote Host 127.0.0.1，Port 4723，Path /
#    caps: platformName=Android, appium:automationName=UiAutomator2, appium:udid=emulator-5554,
#          appium:appPackage=cn.lili.lilishop, appium:appActivity=io.dcloud.PandoraEntry,
#          appium:noReset=true, appium:newCommandTimeout=300
```

失败现场保存在 `screenshots/FAIL_*.png` 与 `logs/*_page.html`，后者包含 `contexts` 与 `titles` 快照，用于事后校准定位。

## 十、补充用例（2026-12-02 检测）

检测方式：先静态审计 12 个用例文件与四个域 Mixin 的对应关系，再用一次性探针脚本对演示环境做定向探测（排序 13 种写法、关键词 7 种形态、分类树全量遍历、SKU 混搭、图片直连），**确认真实行为之后才写断言**，避免「先写用例再猜期望」写出一批靠运气变绿的用例。

### 10.1 新增覆盖（22 条，全部接口层）

| 文件 | 条数 | 补的口子 |
|---|---|---|
| `testcases/test_api_protocol.py` | 6 | 此前没有任何 header 级断言：Content-Type、按字节 UTF-8 解码、错误体必须是 JSON、Cache-Control 与 nosniff、只读接口 405、未注册路径不泄漏、`timestamp` 与响应 `Date` 头的时钟一致性 |
| `testcases/test_api_search_sort.py` | 9 | 排序参数（`search_goods` 支持 `sort` 却零用例）、关键词+分类交集、无效分类不得退化为全量、分类树层级连续性与叶子分类商品覆盖、关键词空格/通配符归一化 |
| `testcases/test_api_integrity.py` | 7 | SKU 归属校验、详情价＝最低 SKU 价、在售商品库存、参数项完整性、缩略图与图集可用性、销量负数体检 |

### 10.2 本次新发现的缺陷

| 编号 | 级别 | 现象 | 固化用例 |
|---|---|---|---|
| BUG-007 | P1 | `sort` 参数不生效：13 种写法（`price asc` / `price_asc` / `price,asc` / `sortBy` / `sortField` / `orderBy` …）返回的价格序列与综合排序逐条相同，首条恒为 111.0，而库内明确存在 0.01 元商品 | `test_price_asc_orders_by_price`（xfail） |
| BUG-008 | P2 | 关键词前后空格未 trim：`手机` 979 条 vs ` 手机 ` 27 条，`   ` 还能搜出 22 条含空格的商品 | `test_surrounding_spaces_are_trimmed`（xfail） |
| BUG-009 | P2 | 关键词 `%` / `_` 未转义：两者都返回全量 24086 条，等同空关键词 | `test_wildcard_chars_do_not_match_everything`（xfail） |
| BUG-010 | P1 | SKU 接口不校验 `goodsId` 与 `skuId` 的归属：A 的 goodsId 配 B 的 skuId 返回 200，并直接给出 B 的 SKU（价格与库存也属于 B） | `test_sku_must_belong_to_goods`（xfail） |
| 观察项 | — | 未注册路径返回 403「未登录或token失效」而非 404：安全性可接受（不暴露路由表），但排障语义错误——路径打错会被 App 当成登录失效去引导重新登录 | `test_unknown_path_is_not_masked_as_business_result`（底线断言） |

### 10.3 两条原用例的口径修正（不是产品回归）

这两条在检测当日长期红灯，本质是断言把数据模型理解错了，留着会变成「每轮都红、每轮都被忽略」的假警报：

1. `test_api_goods::test_search_detail_consistency` —— 搜索列表是 **SKU 维度**逐行返回（同一 `goodsId` 出现多行，`goodsName` 为「华为 1」「华为 2」），详情是 **SPU 维度**（「华为」），原断言要求两者相等必然失败。改为按 `skuId` 对齐名称与价格。
2. `test_api_catalog::test_specs_carry_sku_and_stock` → `test_specs_cover_all_skus` —— `specs` 返回的是整个 SPU 的 SKU 矩阵（5 个 SKU 各带 `quantity` 与 `specValues`），不是「请求的那个 SKU 的规格」。改为断言 `specs` 集合 == 详情 `skuList` 集合、包含请求的 `skuId`、库存逐项一致。

修正后接口回归：**97 passed / 4 skipped / 5 xfailed / 0 failed（42.4s）**。

### 10.4 本次未覆盖（有意留白）

- UI 层未新增用例：本机无 AVD、Appium 未启动，写出来也跑不了。把未验证的 UI 用例塞进回归集只会变成下一轮的红灯噪声，按「优惠券 → 地址管理 → 订单列表/取消 → 退换售后」的顺序补更划算。
- 购物车/订单写操作仍依赖 `LILISHOP_TOKEN`，本次 4 条 skip；这批接口的幂等性与并发（同一 SKU 重复加购、数量并发修改）适合在拿到 token 后补。
- 分页相关的 BUG-001（跨页重复）只是被 xfail 固化，仍未验证「加稳定排序键后是否真的修复」，属于需要后端配合的验证项。

