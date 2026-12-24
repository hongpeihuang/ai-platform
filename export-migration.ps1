<#
.SYNOPSIS
    导出企业 AI 工作台绿色迁移包。
.DESCRIPTION
    将源码、已构建前端、脚本、文档、.env 与 data 数据快照打成 ZIP。
    目标机器解压后运行 start.cmd / start.ps1 / start.sh 即可完成迁移（需要 Python 3.15+）。
    注意：默认包含 .env（可能含 API Key）与数据库，请通过安全渠道传输。
.EXAMPLE
    .\export-migration.ps1
    .\export-migration.ps1 -ExcludeSecrets -Output D:\backup\ai-platform.zip
    .\export-migration.ps1 -NoWheels
#>
param(
    [switch]$ExcludeSecrets,
    [switch]$NoWheels,
    [string]$Output = ""
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$ScriptPath = Join-Path $Root "scripts\migrate.py"
$MigrateArgs = @($ScriptPath, "export")
if ($Output) { $MigrateArgs += @("--output", $Output) }
if ($ExcludeSecrets) { $MigrateArgs += "--exclude-secrets" }
if ($NoWheels) { $MigrateArgs += "--no-wheels" }

if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3.15 --version 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & py -3.15 @MigrateArgs
        exit $LASTEXITCODE
    }
}
if (Get-Command python -ErrorAction SilentlyContinue) {
    & python @MigrateArgs
    exit $LASTEXITCODE
}
Write-Host "未找到 Python 3.15+。请安装 Python 3.15.3 并勾选 Add Python to PATH。" -ForegroundColor Red
exit 1
