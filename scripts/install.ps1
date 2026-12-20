# 将 cad-drawing-segmenter Skill 安装到本机各 AI 的 skills 目录（Windows PowerShell）
#
# 用法：
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -Agents claude-code,cursor -Global
#   powershell -ExecutionPolicy Bypass -File .\scripts\install.ps1 -All -ProjectDir D:\myproject
param(
  [string[]]$Agents = @(),
  [switch]$All,
  [switch]$Global,
  [string]$ProjectDir = (Get-Location).Path
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$SkillSrcs = @((Join-Path $RepoRoot "skills\cad-drawing-segmenter"), (Join-Path $RepoRoot "skills\cad-building-modeler"))
$AllAgents = @("claude-code","cursor","codex","gemini","copilot","windsurf","roo","trae","qwen","agents")

foreach ($src in $SkillSrcs) { if (-not (Test-Path (Join-Path $src "SKILL.md"))) { throw "找不到 Skill 源目录: $src" } }
if ($All) { $Agents = $AllAgents }
if ($Agents.Count -eq 0) {
  $detected = @()
  if (Test-Path (Join-Path $env:USERPROFILE ".claude")) { $detected += "claude-code" }
  if (Test-Path (Join-Path $env:USERPROFILE ".cursor")) { $detected += "cursor" }
  if (Test-Path (Join-Path $env:USERPROFILE ".codex")) { $detected += "codex" }
  if (Test-Path (Join-Path $env:USERPROFILE ".gemini")) { $detected += "gemini" }
  if ($detected.Count -eq 0) { $detected = @("claude-code") }
  $Agents = $detected
}

function Get-GlobalBase([string]$a) {
  switch ($a) {
    "claude-code" { return Join-Path $env:USERPROFILE ".claude\skills" }
    "cursor"      { return Join-Path $env:USERPROFILE ".cursor\skills" }
    "codex"       { return Join-Path $env:USERPROFILE ".codex\skills" }
    "gemini"      { return Join-Path $env:USERPROFILE ".gemini\skills" }
    "copilot"     { return Join-Path $env:USERPROFILE ".copilot\skills" }
    "windsurf"    { return Join-Path $env:USERPROFILE ".codeium\windsurf\skills" }
    "roo"         { return Join-Path $env:USERPROFILE ".roo\skills" }
    "trae"        { return Join-Path $env:USERPROFILE ".trae\skills" }
    "qwen"        { return Join-Path $env:USERPROFILE ".qwen\skills" }
    "agents"      { return Join-Path $env:USERPROFILE ".config\agents\skills" }
    default       { return "" }
  }
}

function Get-ProjectBase([string]$a) {
  switch ($a) {
    "claude-code" { return Join-Path $ProjectDir ".claude\skills" }
    "cursor"      { return Join-Path $ProjectDir ".cursor\skills" }
    "codex"       { return Join-Path $ProjectDir ".agents\skills" }
    "gemini"      { return Join-Path $ProjectDir ".gemini\skills" }
    "copilot"     { return Join-Path $ProjectDir ".github\skills" }
    "windsurf"    { return Join-Path $ProjectDir ".windsurf\skills" }
    "roo"         { return Join-Path $ProjectDir ".roo\skills" }
    "trae"        { return Join-Path $ProjectDir ".trae\skills" }
    "qwen"        { return Join-Path $ProjectDir ".qwen\skills" }
    "agents"      { return Join-Path $ProjectDir ".agents\skills" }
    default       { return "" }
  }
}

Write-Host "Skill 源: $($SkillSrcs -join ', ')"
foreach ($a in $Agents) {
  if ($Global) { $base = Get-GlobalBase $a } else { $base = Get-ProjectBase $a }
  if ([string]::IsNullOrEmpty($base)) { Write-Host "[跳过] 未知 agent: $a"; continue }
  New-Item -ItemType Directory -Force -Path $base | Out-Null
  foreach ($src in $SkillSrcs) {
    $name = Split-Path -Leaf $src
    $dst = Join-Path $base $name
    if (Test-Path $dst) { Remove-Item -Recurse -Force $dst }
    Copy-Item -Recurse -Force $src $dst
    Write-Host "[复制] $a -> $dst"
  }
}

Write-Host ""
Write-Host "完成。重新打开 AI 会话后生效；首次使用前执行: pip install -r `"$RepoRoot\requirements.txt`""
Write-Host "验证: python `"$($SkillSrcs[0])\scripts\make_demo_dxf.py`" --out $env:TEMP\demo.dxf ; python `"$($SkillSrcs[0])\scripts\cad_segmenter.py`" --input $env:TEMP\demo.dxf --out $env:TEMP\demo_out"