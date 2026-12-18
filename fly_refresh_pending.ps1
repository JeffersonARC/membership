# fly_refresh_pending.ps1 - ask PayPal for the current status of every PENDING member CSV on Fly.io
#   powershell -ExecutionPolicy Bypass -File .\fly_refresh_pending.ps1 -AppName jarc-membership
#   add -DryRun to report without changing files, -All to check everything not COMPLETED
param(
    [string]$AppName = "jarc-membership",
    [switch]$DryRun,
    [switch]$All
)
$ErrorActionPreference = "Continue"

# Wake the machine (it auto-stops when idle) so SSH can connect.
try { Invoke-WebRequest "https://$AppName.fly.dev/healthz" -UseBasicParsing | Out-Null } catch {}

$opts = @()
if ($DryRun) { $opts += "--dry-run" }
if ($All)    { $opts += "--all" }
$cmd = ("/usr/local/bin/python /app/refresh_pending.py " + ($opts -join " ")).Trim()

fly ssh console -a $AppName -C $cmd
if ($LASTEXITCODE -ne 0) { Write-Host "Refresh reported errors (see above)." -ForegroundColor Yellow }