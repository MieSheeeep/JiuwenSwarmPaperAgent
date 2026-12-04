<#
.SYNOPSIS
    一键推送 fix/competition-readiness 分支到 GitHub（自动绕过失效的本地代理 127.0.0.1:7897）
.EXAMPLE
    # 方式 A：已有 MieSheeeep/JiuwenSwarmPaperAgent 写权限后直接推 origin
    .\scripts\push_to_github.ps1

    # 方式 B：在 GitHub 点击 Fork 到自己账号（如 lzh5316）后推送到 Fork 发起 PR
    .\scripts\push_to_github.ps1 -ForkOwner lzh5316
#>
param(
    [string]$ForkOwner = "",
    [string]$Branch = "fix/competition-readiness"
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

$CurrentBranch = (git branch --show-current).Trim()
if ($CurrentBranch -ne $Branch) {
    Write-Host "当前分支为 $CurrentBranch，切换到 $Branch ..." -ForegroundColor Yellow
    git checkout $Branch
}

if ($ForkOwner) {
    $ForkUrl = "https://github.com/$ForkOwner/JiuwenSwarmPaperAgent.git"
    $existing = git remote
    if ($existing -contains "fork") {
        git remote set-url fork $ForkUrl
    } else {
        git remote add fork $ForkUrl
    }
    Write-Host "正在推送 $Branch 至 Fork 仓库: $ForkUrl ..." -ForegroundColor Cyan
    git -c http.proxy= -c https.proxy= push -u fork $Branch
    Write-Host "`n推送成功！请打开以下链接创建 Pull Request 合并到主仓 main：" -ForegroundColor Green
    Write-Host "  https://github.com/MieSheeeep/JiuwenSwarmPaperAgent/compare/main...${ForkOwner}:${Branch}?expand=1" -ForegroundColor Yellow
} else {
    Write-Host "正在推送 $Branch 至 origin (MieSheeeep/JiuwenSwarmPaperAgent) ..." -ForegroundColor Cyan
    git -c http.proxy= -c https.proxy= push -u origin $Branch
    Write-Host "`n推送成功！请打开以下链接创建 Pull Request：" -ForegroundColor Green
    Write-Host "  https://github.com/MieSheeeep/JiuwenSwarmPaperAgent/compare/main...${Branch}?expand=1" -ForegroundColor Yellow
}
