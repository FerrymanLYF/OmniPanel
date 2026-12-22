# 启动后端（FastAPI + uvicorn）。首次使用请先在 backend 下创建 venv 并安装依赖。
# 若存在 backend/.env，会自动把其中非空键值注入当前进程（不写系统环境变量）。
param(
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8000,
    [switch]$SkipEnvFile
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$python = Join-Path $backend "venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "未找到后端虚拟环境：$python。请先执行：cd backend; python -m venv venv; venv\Scripts\python.exe -m pip install -r requirements.txt"
}

if (-not $SkipEnvFile) {
    $envFile = Join-Path $backend ".env"
    if (Test-Path $envFile) {
        & (Join-Path $PSScriptRoot "load-env.ps1") -Path $envFile
    } else {
        Write-Host "未找到 backend\.env，使用系统环境变量与 config.yaml"
    }
}

Write-Host "启动后端：http://${HostAddress}:${Port}（Ctrl+C 停止）"
Push-Location $backend
try {
    & $python -m uvicorn app.main:app --host $HostAddress --port $Port
} finally {
    Pop-Location
}
