# fly_setup.ps1 - one-time setup and first deploy of the JARC membership app to Fly.io
# Run from this folder in PowerShell:
#   powershell -ExecutionPolicy Bypass -File .\fly_setup.ps1 -AppName membership
param(
    [string]$AppName = "membership",
    [string]$Region  = "dfw"
)
$ErrorActionPreference = "Continue"   # check $LASTEXITCODE for fly commands instead
Set-Location $PSScriptRoot

function Step($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }

Step "Checking flyctl"
if (-not (Get-Command fly -ErrorAction SilentlyContinue)) {
    Write-Host "flyctl is not installed. Install it with:" -ForegroundColor Yellow
    Write-Host '  iwr https://fly.io/install.ps1 -useb | iex'
    Write-Host "then close and reopen PowerShell and run this script again."
    exit 1
}
fly version

Step "Checking Fly.io login"
fly auth whoami 2>$null
if ($LASTEXITCODE -ne 0) { fly auth login }

Step "Setting app name '$AppName' in fly.toml"
(Get-Content fly.toml) -replace '^app = ".*"', "app = `"$AppName`"" `
                       -replace '^primary_region = "[^"]*"', "primary_region = `"$Region`"" |
    Set-Content fly.toml -Encoding ascii

Step "Creating the app (skipped if it already exists)"
$apps = fly apps list --json | ConvertFrom-Json
if ($apps | Where-Object { $_.Name -eq $AppName -or $_.name -eq $AppName }) {
    Write-Host "App $AppName already exists."
} else {
    fly apps create $AppName
    if ($LASTEXITCODE -ne 0) { Write-Host "App name may be taken. Re-run with -AppName <other-name>." -ForegroundColor Red; exit 1 }
}

Step "Creating the 1 GB data volume 'member_data' (skipped if it exists)"
$vols = fly volumes list -a $AppName --json | ConvertFrom-Json
if ($vols | Where-Object { $_.name -eq "member_data" }) {
    Write-Host "Volume member_data already exists."
} else {
    fly volumes create member_data --region $Region --size 1 -a $AppName --yes
    if ($LASTEXITCODE -ne 0) { Write-Host "Volume creation failed." -ForegroundColor Red; exit 1 }
}

Step "Setting secrets"
$bytes = New-Object byte[] 32
[System.Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
$secretKey = [Convert]::ToBase64String($bytes)
Write-Host "Get these from https://developer.paypal.com > Apps & Credentials (Sandbox tab for testing)."
$clientId = Read-Host "PayPal Client ID"
$secure   = Read-Host "PayPal Secret" -AsSecureString
$clientSecret = [Runtime.InteropServices.Marshal]::PtrToStringAuto(
    [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
fly secrets set --stage -a $AppName "SECRET_KEY=$secretKey" "PAYPAL_CLIENT_ID=$clientId" "PAYPAL_CLIENT_SECRET=$clientSecret"

Step "Deploying (single machine, because the data volume can attach to only one)"
fly deploy --ha=false -a $AppName
if ($LASTEXITCODE -ne 0) { Write-Host "Deploy failed. See the log above, or run: fly logs -a $AppName" -ForegroundColor Red; exit 1 }

Step "Done"
fly status -a $AppName
Write-Host "`nYour app: https://$AppName.fly.dev" -ForegroundColor Green
Write-Host "Next: upload the real member list with  .\fly_upload_members.ps1 -AppName $AppName -CsvPath <path-to-csv>"
