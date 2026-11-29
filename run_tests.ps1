# lilishop App 自动化测试一键入口（Windows / PowerShell 7+）
#
# 用法：
#   .\run_tests.ps1                    # 默认跑 P0 冒烟（smoke）
#   .\run_tests.ps1 -Scope api         # 只跑接口层（不需要设备，约 40s）
#   .\run_tests.ps1 -Scope regression  # 回归（结算/下单等较慢用例）
#   .\run_tests.ps1 -Scope ui -Allure  # 全部 UI 用例 + Allure 原始结果
#   .\run_tests.ps1 -SkipDeviceSetup   # 设备与 Appium 已就绪，跳过准备步骤
#
# 设备准备逻辑不在这里手写 adb 命令，统一调用 driver_util.py：
#   python driver_util.py ensure-device   # 在线则复用，否则拉起 AVD 并等 boot
#   python driver_util.py install-apk     # adb install -r，含冲突/ABI 兜底

param(
    [ValidateSet('smoke', 'regression', 'ui', 'api', 'all')]
    [string]$Scope = 'smoke',
    [switch]$Allure,
    [switch]$SkipDeviceSetup
)

$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$Py = if ($env:LILISHOP_PYTHON) { $env:LILISHOP_PYTHON } else { "python" }
$AppiumBin = if ($env:APPIUM_BIN) { $env:APPIUM_BIN } else { "D:\Android\npm\appium.cmd" }
$AppiumUrl = if ($env:LILISHOP_APPIUM_URL) { $env:LILISHOP_APPIUM_URL } else { "http://127.0.0.1:4723" }

function Ensure-Device {
    Write-Host "[设备] 检查 / 启动模拟器 ..." -ForegroundColor Yellow
    & $Py driver_util.py ensure-device
    if ($LASTEXITCODE -ne 0) { throw "模拟器准备失败（见上方输出）" }
}

function Ensure-Appium {
    $s = curl.exe -s -m 3 "$AppiumUrl/status"
    if ($s) {
        Write-Host "[Appium] 已在运行" -ForegroundColor Green
        return
    }
    Write-Host "[Appium] 启动服务（必须带 allow-insecure，否则切 WebView 时 chromedriver 下载被拒）" -ForegroundColor Yellow
    Start-Process -FilePath $AppiumBin `
        -ArgumentList "server", "--port", "4723", "--allow-insecure", "uiautomator2:chromedriver_autodownload" `
        -WindowStyle Hidden
    for ($i = 0; $i -lt 45; $i++) {
        Start-Sleep -Seconds 2
        $s = curl.exe -s -m 2 "$AppiumUrl/status"
        if ($s) { Write-Host "[Appium] ready" -ForegroundColor Green; return }
    }
    throw "Appium 90s 内未就绪"
}

function Install-Apk {
    Write-Host "[APK] 校验安装状态 ..." -ForegroundColor Yellow
    & $Py driver_util.py install-apk
    if ($LASTEXITCODE -ne 0) { throw "APK 安装失败（见上方输出）" }
}

# ------------------------------------------------------------------ 前置准备
if (-not $SkipDeviceSetup -and $Scope -ne 'api') {
    Ensure-Device
    Ensure-Appium
    Install-Apk
}

# ------------------------------------------------------------------ pytest 参数
$reportName = switch ($Scope) { 'api' { 'api_report.html' } 'ui' { 'ui_report.html' } 'smoke' { 'smoke_report.html' } 'regression' { 'regression_report.html' } default { 'full_report.html' } }
$pytestArgs = @('-m', 'pytest', '-q', '--tb=short',
                "--html=reports/$reportName", '--self-contained-html')

switch ($Scope) {
    'api'        { $pytestArgs += @('-m', 'api') }
    'ui'         { $pytestArgs += @('-m', 'ui') }
    'smoke'      { $pytestArgs += @('-m', 'smoke') }
    'regression' { $pytestArgs += @('-m', 'regression') }
    'all'        { }
}

# Allure 原始结果始终产出（体积小、CI 归档需要）；-Allure 时再顺手生成 HTML
$pytestArgs += @("--alluredir=reports/allure-results", "--clean-alluredir")

Write-Host ""
Write-Host "[执行] & `"$Py`" $($pytestArgs -join ' ')" -ForegroundColor Cyan
& $Py @pytestArgs
$code = $LASTEXITCODE

# ------------------------------------------------------------------ 收尾
Write-Host ""
if (Test-Path "reports/$reportName") {
    Write-Host "[报告] pytest-html: reports/$reportName" -ForegroundColor Green
}
if ($Allure) {
    if (Get-Command allure -ErrorAction SilentlyContinue) {
        allure generate "reports/allure-results" -o "reports/allure-report" --clean | Out-Null
        Write-Host "[报告] Allure: reports/allure-report/index.html" -ForegroundColor Green
    } else {
        Write-Host "[报告] 未安装 allure CLI，原始结果在 reports/allure-results（allure serve 查看）" -ForegroundColor Yellow
    }
}
Write-Host "[取证] 失败截图: screenshots\   页面快照: logs\*_page.html" -ForegroundColor DarkGray

exit $code
