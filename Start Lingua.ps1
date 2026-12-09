$ErrorActionPreference = 'Stop'
$project = $PSScriptRoot
$python = Join-Path $project '.venv\Scripts\python.exe'
$dataDir = Join-Path $env:LOCALAPPDATA 'Lingua'
$pidFile = Join-Path $dataDir 'local-services.json'

function Show-LinguaError([string]$message) {
    Add-Type -AssemblyName System.Windows.Forms
    [System.Windows.Forms.MessageBox]::Show($message, 'Lingua could not start') | Out-Null
}

if (-not (Test-Path -LiteralPath $python)) {
    Show-LinguaError "Lingua's Python environment was not found. Open README.md and complete the one-time setup first."
    exit 1
}

New-Item -ItemType Directory -Path $dataDir -Force | Out-Null
$startedPid = $null

try {
    Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/health' -TimeoutSec 2 | Out-Null
} catch {
    $server = Start-Process -FilePath $python `
        -ArgumentList @('-m', 'uvicorn', 'backend:app', '--host', '127.0.0.1', '--port', '8765') `
        -WorkingDirectory $project -WindowStyle Hidden -PassThru
    $startedPid = $server.Id
}

$ready = $false
for ($attempt = 0; $attempt -lt 60; $attempt++) {
    try {
        Invoke-RestMethod -Uri 'http://127.0.0.1:8765/api/health' -TimeoutSec 2 | Out-Null
        $ready = $true
        break
    } catch {
        Start-Sleep -Milliseconds 500
    }
}

if (-not $ready) {
    if ($startedPid) {
        Stop-Process -Id $startedPid -Force -ErrorAction SilentlyContinue
    }
    Show-LinguaError "Lingua's local server did not start. Check that port 8765 is available, then see README.md."
    exit 1
}

if ($startedPid) {
    @{ serverPid = $startedPid } | ConvertTo-Json | Set-Content -LiteralPath $pidFile -Encoding UTF8
}

Start-Process 'http://127.0.0.1:8765/'
