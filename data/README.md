# data —— 配置与参数表

这个目录承担两类职责，别混淆：

| 文件 | 类型 | 驱动什么 |
|------|------|----------|
| `app.yaml` | **配置**（App 端唯一来源） | AVD 名、UDID、包名、启动 Activity、Appium 地址、APK 路径、测试账号、交易商品、超时 |
| `search_keywords.yaml` | 数据驱动 | UI 层 `testcases/test_search.py` 的关键词矩阵 |
| `search_keywords.json` | 数据驱动 | 接口层 `TestKeywordMatrix` |
| `pagination_cases.json` | 数据驱动 | 接口层 `TestPaginationMatrix` |
| `injection_payloads.json` | 数据驱动 | 接口层 `TestInjectionMatrix` |

## app.yaml（App 端配置）

改这里就能换环境，**不需要改任何 Python 文件**；CI 里用环境变量覆盖更适合，优先级见文末。

| 字段 | 说明 | 对应环境变量 |
|------|------|--------------|
| `device.avd_name` | Android Studio 里的 AVD 名（不是 emulator-5554） | `LILISHOP_AVD` / `ANDROID_AVD` |
| `device.udid` | 已启动模拟器序列号，供 adb 用 | `LILISHOP_UDID` / `ANDROID_UDID` |
| `device.appium_url` | Appium Server 地址 | `LILISHOP_APPIUM_URL` / `APPIUM_URL` |
| `device.apk_path` | 待安装 APK | `LILISHOP_APK` |
| `device.app_package` | 包名 | `LILISHOP_APP_PACKAGE` |
| `device.app_activity` | 启动 Activity | `LILISHOP_APP_ACTIVITY` |
| `device.adb_path` / `emulator_path` | 工具链绝对路径 | `LILISHOP_ADB` / `LILISHOP_EMULATOR` |
| `device.no_reset` | 是否保留登录态 | `LILISHOP_NO_RESET` |
| `account.mobile` / `sms_code` | 测试账号 / 验证码 | `LILISHOP_MOBILE` / `LILISHOP_SMS_CODE` |
| `trade.entry` | 交易入口 `category` 或 `search` | `LILISHOP_TRADE_ENTRY` |
| `trade.keyword` / `goods_id` | 交易用的关键词 / 指定商品 | `LILISHOP_TRADE_KEYWORD` / `LILISHOP_GOODS_ID` |
| `trade.allow_submit` | 是否真的提交订单 | `LILISHOP_ALLOW_SUBMIT` |
| `timeout.page` / `element` | 页面 / 元素等待上限（秒） | `LILISHOP_PAGE_TIMEOUT` / `LILISHOP_ELEMENT_TIMEOUT` |

两种设备模式：

- **AVD 模式（默认）**：不设置 `LILISHOP_UDID`，把 `appium:avd` 交给 Appium，由它启动模拟器；
- **UDID 模式**：设了 `LILISHOP_UDID`（如 `emulator-5554`），直接挂到已启动的模拟器上，适合 CI 自己管模拟器生命周期。

## search_keywords.yaml（UI 关键词矩阵）

| 字段 | 必填 | 说明 |
|------|------|------|
| `id` | ✓ | 用例 id，报告与 `-k` 里可见，必须唯一 |
| `keyword` | ✓ | 搜索词 |
| `smoke` | | `true` 进 smoke 冒烟集，`false` 只进 regression |
| `note` | | 备注，失败提示里会带上 |

## 字段约定

**search_keywords.json**

| 字段 | 必填 | 说明 |
|------|------|------|
| `id` | ✓ | 用例 id，出现在报告和 `-k` 里，全局唯一 |
| `keyword` | ✓ | 搜索词 |
| `expect` | ✓ | `hit` 有结果 / `empty` 必空 |
| `min_total` | | expect=hit 时的 total 下限（线上商品数会变，只写下限） |
| `expect_name_match` | | 是否要求首条商品名包含关键词（分词词设为 false 以免伪失败） |
| `note` | | 给人看的备注，也用于断言失败提示 |

**pagination_cases.json**

| 字段 | 必填 | 说明 |
|------|------|------|
| `id` / `expect` | ✓ | `expect` 取 `ok` 或 `biz_error` |
| `page` / `size` | | 原样透传，可以是字符串，用来测类型错误 |
| `expect_size` | | ok 时精确核对返回的 size（如 0 → 10） |
| `max_size` | | ok 时只要求不超过上限（如 1000 → 100） |
| `min_current` | | 页码归一化下限（如 -1 → 1） |
| `expect_empty` | | 越界页必须返回空数组 |

**injection_payloads.json**

| 字段 | 必填 | 说明 |
|------|------|------|
| `id` / `value` | ✓ | `value` 拼进 `/goods/goods/get/{value}` |
| `risk` | | 风险类别，失败时直接告诉你这是哪类攻击面 |

## 两道保险

1. **`utils/data_loader.py` 在 collect 阶段校验**：文件存在、非空数组、元素是 dict、必填字段齐全、id 不重复。JSON 写错在 `pytest --collect-only` 就炸，不会跑出"0 条用例全绿"的假绿。
2. **断言只写范围不写死数字**：线上商品数、热搜词每天都在变，所以 `total` 只判下限、命中率只判阈值。数据驱动最容易踩的坑就是把 `total=979` 写进 JSON，第二天环境一变全红。

## 加一条用例

在对应文件里追加一个对象即可，`id` 保证唯一：

```json
{ "id": "kw-hit-new", "keyword": "咖啡", "expect": "hit", "min_total": 1, "expect_name_match": true }
```

```yaml
- id: ui-kw-coffee
  keyword: 咖啡
  smoke: false
  note: 新增长尾词
```

验证只跑新增这条：

```powershell
python -m pytest "testcases/test_api_search_matrix.py" -k kw-hit-new
python -m pytest "testcases/test_search.py" -k ui-kw-coffee
```

## 优先级

`环境变量 > data/*.yaml > settings.py 默认值`。

CI 里不落盘改文件，直接用环境变量覆盖：

```powershell
$env:LILISHOP_AVD = "Lilishop_API30"
$env:LILISHOP_UDID = "emulator-5554"   # 设了它就走「直连已启动模拟器」模式
python -m pytest -m smoke
```

