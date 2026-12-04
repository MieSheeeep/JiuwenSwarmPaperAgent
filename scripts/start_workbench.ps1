<#
.SYNOPSIS
    一键启动第 6 组知研 Web 工作台（自动定位真实 Python、按需构建前端与演示流程并打开浏览器）
.EXAMPLE
    .\scripts\start_workbench.ps1
    .\scripts\start_workbench.ps1 -Port 8765
#>
param(
    [int]$Port = 8765,
    [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

function Resolve-RealPython {
    $candidates = @(
        "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe",
        "$env:LOCALAPPDATA\Programs\Python\Python312\python.exe",
        "C:\Python313\python.exe",
        "C:\Python312\python.exe"
    )
    foreach ($p in $candidates) {
        if (Test-Path $p) { return $p }
    }
    foreach ($cmd in (Get-Command python -All -ErrorAction SilentlyContinue)) {
        if ($cmd.Source -and ($cmd.Source -notmatch "WindowsApps")) {
            return $cmd.Source
        }
    }
    throw "未找到可用的 Python 解释器（请避免使用 WindowsApps 商店占位符）。"
}

$Py = Resolve-RealPython
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " 知研 JiuwenSwarmPaperAgent 本地 Web 工作台启动器" -ForegroundColor Cyan
Write-Host " 使用 Python: $Py" -ForegroundColor DarkCyan
Write-Host "============================================================" -ForegroundColor Cyan

# 1. 确保前端生产包存在
if (-not (Test-Path "frontend/dist/index.html")) {
    Write-Host "[1/3] 检测到 frontend/dist 缺失，正在构建前端..." -ForegroundColor Yellow
    Push-Location frontend
    try {
        if (-not (Test-Path "node_modules")) { npm ci }
        npm run build
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[1/3] 前端生产包 frontend/dist 已就绪" -ForegroundColor Green
}

# 2. 确保至少有一份已完成工作流可供「科研流程」页面展示
if (-not (Test-Path "output/framework_agent_memory_demo/workflow.json")) {
    Write-Host "[2/3] 生成 Agent 双时间记忆演示工作流供工作台展示..." -ForegroundColor Yellow
    & $Py -m research generate `
        --study agent_memory `
        --literature-file tests/fixtures/agent_memory_literature_pack.json `
        --output-dir output/framework_agent_memory_demo | Out-Null
} else {
    Write-Host "[2/3] 演示工作流数据已就绪 (output/framework_*)" -ForegroundColor Green
}

$Url = "http://127.0.0.1:$Port/#workflow"
Write-Host "[3/3] 启动本地回环只读服务: $Url" -ForegroundColor Green
Write-Host "      （按 Ctrl+C 停止服务；界面只读浏览，不产生任何 API 消耗）" -ForegroundColor DarkGray

if (-not $NoBrowser) {
    Start-Job -ScriptBlock {
        param($targetUrl)
        Start-Sleep -Seconds 2
        Start-Process $targetUrl
    } -ArgumentList $Url | Out-Null
}

& $Py -m workbench.server --host 127.0.0.1 --port $Port
