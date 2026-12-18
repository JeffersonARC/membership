# fly_download_members.ps1 - copy the completed application files (members/*.csv) to this PC
#   powershell -ExecutionPolicy Bypass -File .\fly_download_members.ps1 -AppName membership
param([string]$AppName = "jarc-membership")
$ErrorActionPreference = "Continue"   # check $LASTEXITCODE for fly commands instead
Set-Location $PSScriptRoot

try { Invoke-WebRequest "https://$AppName.fly.dev/healthz" -UseBasicParsing | Out-Null } catch {}

$dest = Join-Path "downloads" (Get-Date -Format "yyyy-MM-dd_HHmmss")
New-Item -ItemType Directory -Force -Path $dest | Out-Null
fly ssh sftp get -R -a $AppName /data/pending (Join-Path $dest "pending")
Write-Host "Pending files saved to $dest\pending" -ForegroundColor Green
fly ssh sftp get -R -a $AppName /data/members (Join-Path $dest "members")
Write-Host "Member files saved to $dest\members" -ForegroundColor Green
