# 读取 .env 并注入“当前进程”环境变量（不写系统/用户环境变量）
#
# 设计约束：
# - 应用只读 os.environ，不直接解析 .env；本脚本是唯一的 .env 读取入口；
# - 空值跳过写入，但会依次从进程/用户级/机器级环境变量取值注入（密钥可只存系统环境变量）；
# - 输出只展示键名，含 KEY/TOKEN/SECRET/PASSWORD 的值统一脱敏。
[CmdletBinding()]
param(
    [string]$Path = "",
    [switch]$Required,
    [switch]$Print
)

$ErrorActionPreference = "Stop"

if (-not $Path) {
    $repoRoot = Split-Path -Parent $PSScriptRoot
    $Path = Join-Path $repoRoot "backend\.env"
}

if (-not (Test-Path -LiteralPath $Path)) {
    if ($Required) {
        throw "未找到环境变量文件：$Path"
    }
    Write-Host "未找到 $Path，跳过加载（使用系统环境变量与 config.yaml）"
    return
}

$resolved = (Resolve-Path -LiteralPath $Path).Path
$loaded = [ordered]@{}
$origins = @{}
$sensitivePattern = "KEY|TOKEN|SECRET|PASSWORD"

foreach ($line in Get-Content -LiteralPath $resolved -Encoding UTF8) {
    $text = $line.Trim()
    if ($text -eq "" -or $text.StartsWith("#")) { continue }

    if ($text -notmatch '^(?<key>[A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?<value>.*)$') {
        Write-Warning "忽略无法解析的行：$line"
        continue
    }

    $key = $Matches['key']
    $value = $Matches['value'].Trim()

    $quoted = $value.Length -ge 2 -and (
        ($value.StartsWith('"') -and $value.EndsWith('"')) -or
        ($value.StartsWith("'") -and $value.EndsWith("'"))
    )
    if ($quoted) {
        $value = $value.Substring(1, $value.Length - 2)
    } elseif ($value -match '^(?<body>[^#]*?)\s+#') {
        # 未加引号时允许 `VALUE # 注释`，值内部的 #（如 URL 片段）不受影响
        $value = $Matches['body'].Trim()
    }

    if ($value -eq "") {
        # 空值不落盘密钥：依次从进程/用户级/机器级环境变量取值注入，便于密钥只存系统环境变量
        $value = [Environment]::GetEnvironmentVariable($key, "Process")
        if (-not $value) {
            $value = [Environment]::GetEnvironmentVariable($key, "User")
        }
        if (-not $value) {
            $value = [Environment]::GetEnvironmentVariable($key, "Machine")
        }
        if (-not $value) { continue }
        $origins[$key] = "系统环境变量"
    } else {
        $origins[$key] = ".env"
    }

    $loaded[$key] = $value

    if (-not $Print) {
        [Environment]::SetEnvironmentVariable($key, $value, "Process")
    }
}

foreach ($key in $loaded.Keys) {
    $isSecret = ($key -match $sensitivePattern) -and ($key -notmatch '_ENV$')
    $display = if ($isSecret) { "***" } else { $loaded[$key] }
    $origin = if ($origins[$key] -eq "系统环境变量") { "（来自系统环境变量）" } else { "" }
    Write-Host ("  {0}={1}{2}" -f $key, $display, $origin)
}

if ($Print) {
    Write-Host ("预览 {0} 项（未注入），来源：{1}" -f $loaded.Count, $resolved)
} else {
    Write-Host ("已加载 {0} 项（仅当前进程），来源：{1}" -f $loaded.Count, $resolved)
}
