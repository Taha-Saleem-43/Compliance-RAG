# Run after enabling external sharing for the provisioned Grafana dashboard.
param(
    [Parameter(Mandatory=$true)][string]$PublicToken,
    [Parameter(Mandatory=$true)][string]$Cloudflared,
    [string]$Python=".venv/Scripts/python.exe"
)
$ErrorActionPreference="Stop"
Set-Location (Split-Path -Parent $PSScriptRoot)
New-Item -Type Directory -Force .local | Out-Null
$proxy=Start-Process -FilePath (Resolve-Path $Python) -ArgumentList @('scripts/public_dashboard.py',$PublicToken) -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru
$proxy.Id | Set-Content .local/dashboard-proxy.pid
$tunnel=Start-Process -FilePath (Resolve-Path $Cloudflared) -ArgumentList @('tunnel','--no-autoupdate','--protocol','http2','--url','http://127.0.0.1:36791') -WorkingDirectory (Get-Location).Path -RedirectStandardError .local/dashboard-tunnel.log -RedirectStandardOutput .local/dashboard-tunnel.out -WindowStyle Hidden -PassThru
$tunnel.Id | Set-Content .local/dashboard-tunnel.pid
Write-Output "The dashboard-only tunnel address is recorded in .local/dashboard-tunnel.log."
