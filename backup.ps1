# 本地备份脚本（Windows PowerShell）
# 用法：powershell -ExecutionPolicy Bypass -File backup.ps1
# 说明：把 SQLite 数据库与输出目录复制到 backups/ 下，按时间戳命名，不覆盖历史备份。
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$target = Join-Path $root "backups\$stamp"
New-Item -ItemType Directory -Force -Path $target | Out-Null

$db = Join-Path $root "data\study.db"
if (Test-Path $db) {
    Copy-Item $db (Join-Path $target "study.db")
    Write-Host "已备份数据库: data\study.db"
} else {
    Write-Host "未找到 data\study.db，跳过数据库备份"
}

$output = Join-Path $root "output"
if (Test-Path $output) {
    Copy-Item $output (Join-Path $target "output") -Recurse
    Write-Host "已备份输出目录: output\"
}

$uploads = Join-Path $root "uploads"
if (Test-Path $uploads) {
    Copy-Item $uploads (Join-Path $target "uploads") -Recurse
    Write-Host "已备份上传目录: uploads\"
}

Write-Host "备份完成：$target"
