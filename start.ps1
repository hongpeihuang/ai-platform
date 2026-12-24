<#
.SYNOPSIS
    企业 AI 工作台一键启动（Windows PowerShell）。
.DESCRIPTION
    自动检测 Python、生成 .env、创建 .venv、安装依赖、检查前端产物并启动服务。
    依赖说明：需要 Python 3.15+（当前最新稳定版 3.15.3）。优先使用 Windows 自带的 py 启动器
    选择 3.15，找不到时再尝试 PATH 中的 python；不会卸载或影响机器上已有的旧 Python。
.EXAMPLE
    .\start.ps1
    .\start.ps1 -Port 8010 -NoBrowser
#>
param(
    [switch]$NoBrowser,
    [int]$Port = 0,
    [string]$BindHost = ""
)

$ErrorActionPreference = "Stop"
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$ScriptPath = Join-Path $Root "scripts\deploy.py"
$DeployArgs = @($ScriptPath, "start")
if ($NoBrowser) { $DeployArgs += "--no-browser" }
if ($Port -gt 0) { $DeployArgs += @("--port", "$Port") }
if ($BindHost) { $DeployArgs += @("--host", $BindHost) }

if (Get-Command py -ErrorAction SilentlyContinue) {
    & py -3.15 --version 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & py -3.15 @DeployArgs
        exit $LASTEXITCODE
    }
}
if (Get-Command python -ErrorAction SilentlyContinue) {
    & python @DeployArgs
    exit $LASTEXITCODE
}
Write-Host "未找到 Python 3.15+。请安装 Python 3.15.3 并勾选 Add Python to PATH（或使用 py 启动器）后重试。" -ForegroundColor Red
exit 1
