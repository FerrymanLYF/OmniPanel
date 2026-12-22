# 一键回归：后端测试 + 编译检查 + 前端生产构建（M6-01 回归清单的可执行版本）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$python = Join-Path $backend "venv\Scripts\python.exe"

if (-not (Test-Path $python)) {
    throw "未找到后端虚拟环境：$python"
}

Push-Location $backend
try {
    Write-Host "==> pytest"
    & $python -m pytest tests -q
    if ($LASTEXITCODE -ne 0) { throw "pytest 失败" }

    Write-Host "==> compileall"
    & $python -m compileall -q app tests
    if ($LASTEXITCODE -ne 0) { throw "compileall 失败" }
} finally {
    Pop-Location
}

Push-Location $frontend
try {
    Write-Host "==> npm run build"
    npm run build
    if ($LASTEXITCODE -ne 0) { throw "前端构建失败" }
} finally {
    Pop-Location
}

Write-Host "回归通过：后端测试 / 编译检查 / 前端构建"
