# fly_upload_members.ps1 - replace the current member list on the Fly.io volume
#   powershell -ExecutionPolicy Bypass -File .\fly_upload_members.ps1 -AppName membership -CsvPath .\current_members.csv
param(
    [string]$AppName = "membership",
    [Parameter(Mandatory = $true)][string]$CsvPath
)
$ErrorActionPreference = "Continue"   # check $LASTEXITCODE for fly commands instead
if (-not (Test-Path $CsvPath)) { Write-Host "File not found: $CsvPath" -ForegroundColor Red; exit 1 }

# Wake the machine (it auto-stops when idle) so SSH can connect.
try { Invoke-WebRequest "https://$AppName.fly.dev/healthz" -UseBasicParsing | Out-Null } catch {}

# sftp put will not overwrite, so upload to a temp name and move it into place.
fly ssh console -a $AppName -C "rm -f /data/current_members.upload"
fly ssh sftp put -a $AppName $CsvPath /data/current_members.upload
fly ssh console -a $AppName -C "mv -f /data/current_members.upload /data/current_members.csv"

$r = Invoke-WebRequest "https://$AppName.fly.dev/healthz" -UseBasicParsing
Write-Host "Uploaded. Health check: $($r.Content)" -ForegroundColor Green
