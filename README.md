# lilishop 商城 App 端自动化测试

基于 Appium + pytest 的 Android 端 UI 自动化项目，被测对象为 lilishop-uniapp 开源的 B2B2C 商城 App（v4.5.4，包名 `cn.lili.lilishop`）。测试范围仅限 Android App，不包含 H5 与微信小程序。

## 一、项目概况

| 项 | 内容 |
|---|---|
| 设备环境 | Android Studio AVD（API 30 / x86），APK 通过 `adb install` 部署，不使用真机 |
| 技术栈 | Python 3.10、pytest、Appium-Python-Client 6.x、UiAutomator2、Allure |
| 用例规模 | 147 条，其中 App UI 30 条、接口回归 117 条 |
| UI 分层 | `smoke` / `regression` / `trade` 三级 marker |
| 实测结果 | 接口 117 条：106 passed / 4 skipped / 6 xfailed / 1 xpassed / 0 failed（40s）；UI 冒烟 15 条：11 passed / 4 skipped / 0 failed（9m21s）；UI 浏览链路 6 条：4 passed / 2 xfailed。全量 131 条的历史结果见「十二」 |
| 缺陷产出 | P1 五条、P2 八条、观察项十条 |

UI 侧的 4 条 skip 由登录环节导致：短信登录点击「获取验证码」后触发滑动拼图人机校验，无法自动化通过。`LoginPage` 抛出自定义 `LoginError`，由 fixture 转为 `pytest.skip` 并注明原因，避免环境限制被误报为用例失败。

## 二、架构分层

```
配置层  settings.py + data/*.yaml      环境变量 > YAML > 默认值
驱动层  driver_util.py                 caps 构建、AVD 启动、APK 安装、会话生命周期
公共层  pages/base_page.py、conftest.py 等待封装、上下文切换、fixture、失败取证
页面层  pages/*_page.py                Page Object，仅封装操作与判据
用例层  testcases/ui/、testcases/api/  按被测层分目录；目录决定加载哪套 conftest
工具层  utils/goods_sampler.py         可售商品采样（详情/SKU 用例的公共测试数据）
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

接口有数据而 App 未渲染，定位为前端取数或渲染问题。该缺陷固化为 `testcases/ui/test_search.py::TestSearch::test_search_result_has_goods`，标记 `xfail(strict=False)`，修复后转为 XPASS。

BUG-001（分页重复）固化为 `testcases/api/test_api_goods.py::TestGoodsSearch::test_pagination_no_duplicate`。推测原因为 ES 按 `_score` 排序，同分商品分页游标漂移，建议追加 `goodsId` 作为稳定排序键。该缺陷复现依赖索引状态：2026-12-03 复跑时两页恰好无重叠（xpass），属于「缺陷未复现」而不是「已修复」，因此保留 xfail 不动。

BUG-011（待审核商品被当成已下架）由 2026-12-03 的数据变化暴露：商品「华为」在 10:40 被编辑后进入 `authFlag=TOBEAUDITED`，详情仍是 `marketEnable=UPPER`、5 个 SKU 全部 UPPER，但 `/goods/goods/sku` 返回 11001「商品已下架」，规格面板打不开；而该商品在搜索列表里依然可见。这也是新增 `utils/goods_sampler.py` 的直接原因——详情/SKU 用例不能再盲目取列表第 1 条。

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
# 0) 装依赖：UI 层需要 selenium + Appium；接口层只依赖 requests
#    （`python -m pytest testcases/api` 在没有模拟器、没装 Appium 的机器上也能跑）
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
.\run_tests.ps1 -Scope smoke        # 可选 ui / regression / api / all
python -m pytest testcases/api -q   # 只跑接口层：不加载 UI conftest，无需 AVD / Appium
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

### 10.1 新增覆盖（23 条，全部接口层）

| 文件 | 条数 | 补的口子 |
|---|---|---|
| `testcases/api/test_api_protocol.py` | 6 | 此前没有任何 header 级断言：Content-Type、按字节 UTF-8 解码、错误体必须是 JSON、Cache-Control 与 nosniff、只读接口 405、未注册路径不泄漏、`timestamp` 与响应 `Date` 头的时钟一致性 |
| `testcases/api/test_api_search_sort.py` | 9 | 排序参数（`search_goods` 支持 `sort` 却零用例）、关键词+分类交集、无效分类不得退化为全量、分类树层级连续性与叶子分类商品覆盖、关键词空格/通配符归一化 |
| `testcases/api/test_api_integrity.py` | 8 | SKU 归属校验、详情价＝最低 SKU 价、在售商品库存、参数项完整性、缩略图与图集可用性、销量负数体检、待审核商品的状态文案 |

### 10.2 本次新发现的缺陷

| 编号 | 级别 | 现象 | 固化用例 |
|---|---|---|---|
| BUG-007 | P1 | `sort` 参数不生效：13 种写法（`price asc` / `price_asc` / `price,asc` / `sortBy` / `sortField` / `orderBy` …）返回的价格序列与综合排序逐条相同，首条恒为 111.0，而库内明确存在 0.01 元商品 | `test_price_asc_orders_by_price`（xfail） |
| BUG-008 | P2 | 关键词前后空格未 trim：`手机` 979 条 vs ` 手机 ` 27 条，`   ` 还能搜出 22 条含空格的商品 | `test_surrounding_spaces_are_trimmed`（xfail） |
| BUG-009 | P2 | 关键词 `%` / `_` 未转义：两者都返回全量 24086 条，等同空关键词 | `test_wildcard_chars_do_not_match_everything`（xfail） |
| BUG-010 | P1 | SKU 接口不校验 `goodsId` 与 `skuId` 的归属：A 的 goodsId 配 B 的 skuId 返回 200，并直接给出 B 的 SKU（价格与库存也属于 B） | `test_sku_must_belong_to_goods`（xfail） |
| BUG-011 | P1 | 待审核商品对用户呈现为「已下架」：`authFlag=TOBEAUDITED` 的商品仍在搜索列表可见、详情 `marketEnable=UPPER`，但 SKU 接口返回 11001「商品已下架」，选规格直接失败。文案与实际状态不符，购买路径断在最后一步 | `test_pending_audit_state_is_reported_truthfully`（xfail） |
| 观察项 | — | 未注册路径返回 403「未登录或token失效」而非 404：安全性可接受（不暴露路由表），但排障语义错误——路径打错会被 App 当成登录失效去引导重新登录 | `test_unknown_path_is_not_masked_as_business_result`（底线断言） |

### 10.3 两条原用例的口径修正（不是产品回归）

这两条在检测当日长期红灯，本质是断言把数据模型理解错了，留着会变成「每轮都红、每轮都被忽略」的假警报：

1. `testcases/api/test_api_goods::test_search_detail_consistency` —— 搜索列表是 **SKU 维度**逐行返回（同一 `goodsId` 出现多行，`goodsName` 为「华为 1」「华为 2」），详情是 **SPU 维度**（「华为」），原断言要求两者相等必然失败。改为按 `skuId` 对齐名称与价格。
2. `testcases/api/test_api_catalog::test_specs_carry_sku_and_stock` → `test_specs_cover_all_skus` —— `specs` 返回的是整个 SPU 的 SKU 矩阵（5 个 SKU 各带 `quantity` 与 `specValues`），不是「请求的那个 SKU 的规格」。改为断言 `specs` 集合 == 详情 `skuList` 集合、包含请求的 `skuId`、库存逐项一致。

修正后接口回归：**97 passed / 4 skipped / 5 xfailed / 1 xpassed / 0 failed（约 60s）**。

### 10.4 本次未覆盖（有意留白）

- UI 层未新增用例：本机无 AVD、Appium 未启动，写出来也跑不了。把未验证的 UI 用例塞进回归集只会变成下一轮的红灯噪声，按「优惠券 → 地址管理 → 订单列表/取消 → 退换售后」的顺序补更划算。
- 购物车/订单写操作仍依赖 `LILISHOP_TOKEN`，本次 4 条 skip；这批接口的幂等性与并发（同一 SKU 重复加购、数量并发修改）适合在拿到 token 后补。
- 分页相关的 BUG-001（跨页重复）只是被 xfail 固化，仍未验证「加稳定排序键后是否真的修复」，属于需要后端配合的验证项。

## 十一、目录结构重构（2026-12-03）

```
testcases/
├── conftest.py           # 只做 sys.path 引导 + 运行信息，不 import selenium / Appium
├── ui/
│   ├── conftest.py       # driver / app / logged_in / home / reset_ui_state / 失败取证
│   └── test_smoke.py …   # 4 个文件、24 条用例
└── api/
    ├── conftest.py       # api / api_authed，只依赖 requests
    └── test_api_*.py     # 11 个文件、107 条用例
utils/goods_sampler.py    # 可售商品采样（详情 / SKU / 库存用例共用）
```

三条取舍：

1. **依赖按目录隔离**。以前根 conftest 同时 import `BasePage` 和 `LilishopClient`，跑接口用例也要求装 Appium + selenium（少装一个包连收集都失败）。现在 UI 依赖只在 `testcases/ui/conftest.py`，接口依赖只在 `testcases/api/conftest.py`，根目录只剩 `sys.path` 引导。
2. **跑接口层用目录、不用 marker**。`pytest testcases/api` 只加载接口 conftest；`-m api` 仍会收集 ui 目录、顺带 import selenium。因此 `run_tests.ps1 -Scope api` 与 `-Scope ui` 都改成传目录，`smoke` / `regression` 继续用 marker 跨层筛 P0/P1。
3. **测试数据统一收口到 `utils/goods_sampler.py`**。搜索列表不过滤上下架与审核状态，直接取第 1 条会让四个详情/SKU 用例红在数据上（BUG-011 就是这样暴露的）。采样口径：详情 200 + `marketEnable=UPPER` + `authFlag=PASS` + 库存 > 0 + SKU 接口实际可用。

验证结果：

- `python -m pytest --collect-only -q` → **131 collected**（UI 24 + 接口 107，与重构前一致，无漏用例）
- `python -m pytest testcases/api -q` → **97 passed / 4 skipped / 5 xfailed / 1 xpassed / 0 failed（约 60s）**
- 接口层收集时不再打印「被测设备」日志，证明 `testcases/ui/conftest.py` 未被加载，接口回归已可脱离 Appium 独立执行

## 十二、全量检测（2026-12-03）

设备链路：`driver_util.py ensure-device` 拉起 AVD `emulator-5554` → `install-apk` 部署 v4.5.4 → 启动 Appium 4.0.1 → 一次跑完 131 条（接口 107 + UI 24 串行）。

全量结果（首次跑，17m10s）：

- **接口段 107 条**：0 failed，4 条交易用例因未注入 `LILISHOP_TOKEN` skip，5 条已知缺陷 xfail；BUG-001 本次未复现，按 `strict=False` 记 XPASS。
- **UI 段 24 条**：17 passed、6 skip（登录人机校验 + 4 条交易前置）、1 xfail（BUG-006 结果页空白）、1 failed。
- 唯一 failed：`TestLoginGuard::test_graphic_captcha_is_reported_explicitly`。

失败定性：**用例缺陷，不是产品缺陷**。堆栈停在 `page.open_from_mine()` → `wait_login_page()` 抛 `LoginError`，而用例只把 `try` 包在 `wait_sms_sent()` 上，没包「进登录页」这一步——本环境一进登录页就挂图形码，异常直接冒到用例层。另外两条抛错路径文案不一致：进页面被拦那条只说「需人工过码或接 OCR」，没给 `no_reset` / 关闭人机校验的处理办法，用例第二段断言同样过不去。

修复：

1. `pages/login_page.py` 抽出统一常量 `CAPTCHA_HINT`，进页面被拦与点「获取验证码」后被拦共用同一份文案（含「图形验证码/滑动拼图」+ `no_reset` + 关闭人机校验）。
2. `test_login.py` 把 `open_from_mine` → 填手机号 → 勾协议 → 点获取验证码 → `wait_sms_sent` 整体纳入 `try`，两种拦截时机按同一口径断言；无人机校验时仍 skip。

复验：`pytest testcases/ui/test_login.py -k graphic_captcha` → **1 passed（93s）**。`reports/full_report.html` 保留首次全量的原始结果（含该条失败），作为修复前的证据。

## 十三、补充用例与项目优化（2026-12-03）

这一轮先做静态审计 + 设备探针，再按「真实行为」写断言：3 个 Appium 探针（分类栏结构、我的订单子页、热点词节点）先把页面结构摸清，避免把定位错误写成产品缺陷。

### 13.1 新增 16 条（接口 10 + UI 6）

| 文件 | 条数 | 补的口子 |
|---|---|---|
| `testcases/api/test_api_member_login.py` | 4 | 登录是唯一「公开但涉及凭据」的接口，此前只有一条缺 uuid 的 header 用例。补错误凭据矩阵（验证码错 / 手机号格式非法 / 缺 code）：HTTP 4xx、业务码非 200、**不返回任何 token**、失败提示不泄露 Java 内部信息 |
| `testcases/api/test_api_public_edges.py` | 6 | 三类「不报错但语义错」的静默问题：未知 query 参数不得改变总量/首条商品；热搜词默认参数非空且不重复；`count` 参数必须生效（BUG-012）；非法分类 id 必须返回空、不能退化成整棵树 |
| `testcases/ui/test_browse_flow.py` | 6 | 浏览链路此前只有交易前置在跑、没有独立判据。补：左栏一级分类结构与页头噪音、点一级展开二级宫格、点二级进结果页、分类结果页商品渲染（BUG-006）、未登录点「我的订单」的拦截（BUG-013）、热搜词点击入口 |

### 13.2 顺手修掉的 5 个「用例/页面对象」缺陷

都不是产品问题，而是脚本自身写错、会让用例以「点了没反应」的形式长期假红：

1. `CategoryPage.first_level_names` 把页头「商品分类」当成第一个一级分类（噪音词漏了它），`open_first_category` 于是点了标题，分类链路整条走不通。
2. 分类页改为**结构定位**：左栏 `[class*='left-aside'] [class*='f-item']`、右栏 `[class*='t-list'] [class*='t-item']`，不再靠整页文本拆分猜。
3. `GoodsDetailPage.open_from_category` 点完一级分类后 `to_webview()` 会跳到**残留的旧页面**（handle 复用），现改为按路由 `pages/navigation/search` 严格切换，并把 BUG-006 写进报错文案。
4. `SearchPage.hot_words / search_hot_word` 按全页文本点，会命中输入框里与首个热搜词同名的 placeholder（点了没反应）。改为限定 `[class*='keywordBox'] [class*='wes']`。
5. `LoginPage.login` 顺序错误：先打开登录页、再回「我的」页判断登录态，登录页窗口被挤掉，`wait_login_page` 等一个已不存在的页面（冒烟里表现为 4 个 fixture ERROR）。改为**先判断登录态**、再打开登录页。

配套在 `BasePage` 新增两个可复用能力：`js_texts(selector)` 读结构内文本、`js_click_css_text(selector, text)` 在指定容器内按文本点击（中文仍内联进脚本，规避 arguments 乱码）。

### 13.3 本轮新发现的缺陷

| 编号 | 级别 | 现象 | 固化用例 |
|---|---|---|---|
| BUG-012 | P2 | 热搜词接口 `count` 参数被忽略：`count=0` / `count=100` 都返回固定 5 条，运营无法按需控制展示数量 | `test_count_param_is_honored`（xfail） |
| BUG-013 | P2 | 未登录点「我的订单」直接进入订单页，只显示「全部/待付款/待发货…」空列表，没有任何登录提示，用户会误以为自己没有订单 | `test_mine_order_entry_requires_login`（xfail） |
| BUG-006（范围扩大） | P1 | 结果页列表空白不只影响关键词搜索：**分类 → 二级分类**也跳同一个结果页，同样只有排序栏、无商品卡片。即 App 内所有商品列表入口都取不到商品，交易链路（加购→结算→下单）在 UI 层完全不可达 | `test_category_result_page_renders_goods`（xfail） |

### 13.4 验证结果

- `pytest --collect-only -q` → **147 collected**（UI 30 + 接口 117）
- `pytest testcases/api -q` → **106 passed / 4 skipped / 6 xfailed / 1 xpassed / 0 failed（40s）**
- `pytest testcases/ui/test_browse_flow.py -q` → **4 passed / 2 xfailed（7m00s）**
- `pytest testcases/ui/test_login.py -q` → **2 passed / 3 skipped（4m11s，跳过原因均为环境人机校验）**
- `pytest testcases/ui -m smoke -q` → **11 passed / 4 skipped / 0 failed（9m21s）**，4 条 skip 均为登录人机校验导致的交易/登录前置阻断





