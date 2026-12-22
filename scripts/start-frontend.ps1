# 启动前端开发服务器（Vite）。node_modules 缺失时自动安装依赖。
param(
    [int]$Port = 5173
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$frontend = Join-Path $root "frontend"

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "未找到 npm，请先安装 Node.js 18+"
}

Push-Location $frontend
try {
    if (-not (Test-Path (Join-Path $frontend "node_modules"))) {
        Write-Host "首次启动，安装前端依赖…"
        npm install
    }
    Write-Host "启动前端：http://127.0.0.1:${Port}（Ctrl+C 停止）"
    npm run dev -- --host 127.0.0.1 --port $Port
} finally {
    Pop-Location
}
