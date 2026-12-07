# 本机快捷入口：只使用 mise 已安装的版本，不安装或更改全局工具。
$ErrorActionPreference = 'Stop'
$uvRoot = & mise where uv@0.12.15
if ($LASTEXITCODE -ne 0) { throw '未找到已安装的 uv 0.12.15，请使用现有 uv 执行 README 中的标准命令。' }
$pythonRoot = & mise where python@3.11.16
if ($LASTEXITCODE -ne 0) { throw '未找到已安装的 Python 3.11.16，请使用现有 Python 执行 README 中的标准命令。' }
$uvExe = Join-Path $uvRoot 'uv.exe'
$pythonExe = Join-Path $pythonRoot 'python.exe'
$savedAdb = $env:ADBUTILS_ADB_PATH
$savedPythonEncoding = $env:PYTHONIOENCODING
Push-Location $PSScriptRoot
try {
    $env:PYTHONIOENCODING = 'utf-8'
    if (-not $env:ADBUTILS_ADB_PATH -and (Test-Path -LiteralPath 'D:\adb\adb.exe')) {
        $env:ADBUTILS_ADB_PATH = 'D:\adb\adb.exe'
    }
    if ($args.Count -gt 0 -and $args[0] -eq 'test') {
        & $uvExe --cache-dir .uv-cache run --frozen --no-python-downloads --python $pythonExe pytest -q
    } elseif ($args.Count -gt 0 -and $args[0] -eq 'sync') {
        & $uvExe --cache-dir .uv-cache sync --frozen --no-python-downloads --python $pythonExe
    } else {
        & $uvExe --cache-dir .uv-cache run --frozen --no-python-downloads --python $pythonExe phoneflow @args
    }
    $runExitCode = $LASTEXITCODE
} finally {
    $env:ADBUTILS_ADB_PATH = $savedAdb
    $env:PYTHONIOENCODING = $savedPythonEncoding
    Pop-Location
}
exit $runExitCode
