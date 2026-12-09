$ErrorActionPreference = 'SilentlyContinue'
$python = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '.venv\Scripts\python.exe'))
$pidFile = Join-Path $env:LOCALAPPDATA 'Lingua\local-services.json'
if (-not (Test-Path -LiteralPath $pidFile)) { exit 0 }

try { $services = Get-Content -LiteralPath $pidFile -Raw | ConvertFrom-Json } catch { exit 0 }
foreach ($prop in $services.PSObject.Properties) {
    $servicePid = [int]$prop.Value
    $process = Get-Process -Id $servicePid -ErrorAction SilentlyContinue
    if ($process -and $process.Path -and [System.IO.Path]::GetFullPath($process.Path) -ieq $python) {
        Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
    }
}
Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
