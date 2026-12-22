# 启动后端（FastAPI + uvicorn）。首次使用请先在 backend 下创建 venv 并安装依赖。
param(
    [string]$HostAddress = "127.0.0.1",
    [int]$Port = 8000
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$python = Join-Path $backend "venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "未找到后端虚拟环境：$python。请先执行：cd backend; python -m venv venv; venv\Scripts\python.exe -m pip install -r requirements.txt"
}

Write-Host "启动后端：http://${HostAddress}:${Port}（Ctrl+C 停止）"
Push-Location $backend
try {
    & $python -m uvicorn app.main:app --host $HostAddress --port $Port
} finally {
    Pop-Location
}
