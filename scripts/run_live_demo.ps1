<#
.SYNOPSIS
    第 6 组《大数据项目实践》结题答辩现场一键演示脚本（离线零费用，30 秒全流程复现）
.DESCRIPTION
    自动绕过 Windows Store 的 WindowsApps\python.exe 占位符，定位本机真实 Python 3.12/3.13，
    依次演示：
      1. 环境与能力只读自检 (doctor)
      2. 选题锦标赛与排序裁决 (tournament)
      3. Agent 双时间记忆引擎端到端出稿 + 图件 + L1-L4 四层质检 (agent_memory)
      4. 跨主题泛化演示 (pilot_pruning)
      5. 双模诚实降级演示 (--enable-model --use-sdk --compile-pdf)
      6. 可选：运行全量离线回归测试 (-RunTests)
.EXAMPLE
    .\scripts\run_live_demo.ps1
    .\scripts\run_live_demo.ps1 -RunTests
#>
param(
    [switch]$RunTests,
    [string]$OutBase = "runtime/live_demo"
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
    throw "未找到可用的 Python 解释器（请避免使用 WindowsApps 商店占位符，或安装 Python 3.12+）。"
}

$Py = Resolve-RealPython
Write-Host "============================================================" -ForegroundColor Cyan
Write-Host " 第 6 组 JiuwenSwarmPaperAgent 结题答辩现场演示" -ForegroundColor Cyan
Write-Host " 使用解释器: $Py" -ForegroundColor DarkCyan
Write-Host "============================================================" -ForegroundColor Cyan

if (Test-Path $OutBase) {
    Remove-Item -Recurse -Force $OutBase
}
New-Item -ItemType Directory -Force -Path $OutBase | Out-Null

Write-Host "`n[1/5] 环境与能力只读自检 (python -m research doctor)" -ForegroundColor Yellow
& $Py -m research doctor --skip-api-probe

Write-Host "`n[2/5] 选题锦标赛与多候选排序 (TopicTournament CLI)" -ForegroundColor Yellow
& $Py -m research.workflow --project "$OutBase/tournament" tournament `
    --literature-file tests/fixtures/agent_memory_literature_pack.json --auto-fallback

Write-Host "`n[3/5] Agent 双时间记忆论文端到端生成 + L1-L4 四层质检 (agent_memory)" -ForegroundColor Yellow
& $Py -m research generate `
    --study agent_memory `
    --literature-file tests/fixtures/agent_memory_literature_pack.json `
    --output-dir "$OutBase/agent_memory"

Write-Host "`n[4/5] 跨主题泛化演示：Pilot 剪枝审计论文生成 (pilot_pruning)" -ForegroundColor Yellow
& $Py -m research generate `
    --study pilot_pruning `
    --literature-file tests/fixtures/sample_literature_pack.json `
    --output-dir "$OutBase/pilot_pruning"

Write-Host "`n[5/5] 双模诚实降级演示 (--enable-model --use-sdk --compile-pdf)" -ForegroundColor Yellow
& $Py -m research generate `
    --study agent_memory `
    --literature-file tests/fixtures/agent_memory_literature_pack.json `
    --output-dir "$OutBase/fallback_demo" `
    --enable-model --use-sdk --compile-pdf

Write-Host "`n============================================================" -ForegroundColor Green
Write-Host " 现场演示产物汇总（全部 4 层质检结果）" -ForegroundColor Green
Write-Host "============================================================" -ForegroundColor Green
foreach ($run in @("agent_memory", "pilot_pruning", "fallback_demo")) {
    $vrPath = Join-Path $OutBase "$run/verification/verification_report.json"
    $vr = Get-Content $vrPath -Raw -Encoding UTF8 | ConvertFrom-Json
    Write-Host (" - {0,-15} | 四层质检: {1} ({2}/{3} PASS) | 论文: {4}" -f `
        $run, $vr.overall_status, $vr.summary_metrics.layers_passed, $vr.summary_metrics.layers_total, `
        (Join-Path $OutBase "$run/paper.tex")) -ForegroundColor Green
}

Write-Host "`n可打开向老师展示的文件：" -ForegroundColor Cyan
Write-Host "  1. 论文生成报告 : $(Resolve-Path "$OutBase/agent_memory/GENERATION_REPORT.md")"
Write-Host "  2. ICLR 论文源码: $(Resolve-Path "$OutBase/agent_memory/paper.tex")"
Write-Host "  3. 定量实验图 1 : $(Resolve-Path "$OutBase/agent_memory/figures/figure-1.png")"
Write-Host "  4. 定量实验图 2 : $(Resolve-Path "$OutBase/agent_memory/figures/figure-2.png")"
Write-Host "  5. 四层质检报告 : $(Resolve-Path "$OutBase/agent_memory/verification/verification_report.json")"

if ($RunTests) {
    Write-Host "`n[附加] 运行离线核心 + 端到端自动化回归测试 (pytest)" -ForegroundColor Yellow
    & $Py -m pytest tests -m "offline_core or e2e_offline" --ignore=tests/test_proxy_tokenizer.py -q --tb=short
}

Write-Host "`n演示完成！" -ForegroundColor Green
