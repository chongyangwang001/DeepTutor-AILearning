#requires -Version 5.1
# Keep the launcher terminal open through the batch wrapper and use UTF-8 for
# Chinese status text in Windows PowerShell 5.1.
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
. (Join-Path $PSScriptRoot 'startup-health.ps1')
$LogDir = Join-Path $Root '.runtime-logs'
New-Item -ItemType Directory -Force $LogDir | Out-Null

Write-Host "[1/4] Check Python environment..." -ForegroundColor Cyan
if (!(Test-Path "$Root\.venv\Scripts\python.exe")) { python -m venv "$Root\.venv" }
$Python = "$Root\.venv\Scripts\python.exe"
# A missing package is expected on first launch. Catch it inside Python:
# PowerShell 5.1 can turn redirected native stderr into a terminating error
# under ErrorActionPreference=Stop before LASTEXITCODE is checked.
& $Python -c @'
import sys
try:
    from importlib.metadata import version
    version('ailearning')
    import uvicorn, fastapi, httpx, bcrypt, jose
except Exception:
    sys.exit(1)
'@
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Installing backend dependencies; the first run may take several minutes...' -ForegroundColor Cyan
    & $Python -m pip install -e . --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw 'Backend dependency installation failed. Check the pip output above and retry.' }
}

Write-Host "[2/4] Check frontend dependencies..." -ForegroundColor Cyan
if (!(Test-Path "$Root\web\node_modules")) { Push-Location "$Root\web"; npm ci; Pop-Location }

function Test-PortListening([int]$Port) {
    return [bool](Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1)
}

Write-Host "[3/4] Check and start backend..." -ForegroundColor Cyan
$BackendPort = [int](& $Python -c "from deeptutor.services.setup import get_backend_port; print(get_backend_port())")
$BackendProcess = $null
$FrontendProcess = $null
$BackendLogs = @("$LogDir\backend.out.log", "$LogDir\backend.err.log")
if (!(Test-PortListening $BackendPort)) {
    # Keep the backend attached to the launcher console. Closing that console
    # must stop the whole local stack instead of leaving a stale API process.
    $BackendProcess = Start-Process -FilePath $Python -ArgumentList '-u','-m','deeptutor.api.run_server' -WorkingDirectory $Root -NoNewWindow -PassThru -Wait:$false
}
Wait-StartupService -Name 'Backend' -Uri "http://127.0.0.1:$BackendPort/" -ExpectedText 'Welcome to ailearning API' -Process $BackendProcess -Logs $BackendLogs

Write-Host "[4/4] Check and start frontend..." -ForegroundColor Cyan
$FrontendPort = 3782
$PortRecord = Join-Path $Root 'web\.next\dev-port.json'
if (Test-Path $PortRecord) {
    try { $FrontendPort = [int]((Get-Content $PortRecord -Raw | ConvertFrom-Json).port) } catch { $FrontendPort = 3782 }
    if ($FrontendPort -lt 1 -or $FrontendPort -gt 65535) { $FrontendPort = 3782 }
}
if (Test-PortListening $FrontendPort) {
    Write-Host "Existing frontend on port $FrontendPort will be reused." -ForegroundColor DarkGray
    $existingFrontendConnection = Get-NetTCPConnection -LocalPort $FrontendPort -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($existingFrontendConnection) {
        $existingFrontendProcessId = $existingFrontendConnection.OwningProcess
        $existingFrontendProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$existingFrontendProcessId"
        Write-Host "现有前端由进程 $existingFrontendProcessId 运行，本次不会接管；请先关闭旧启动窗口。" -ForegroundColor Yellow
    }
} else {
    # Binding catches Windows excluded ranges as well as occupied ports.
    $ChosenPort = & node "$Root\web\scripts\dev.mjs" --hostname 0.0.0.0 --port $FrontendPort --resolve-port
    if ($LASTEXITCODE -ne 0) { throw "No available frontend port was found." }
    if ([int]$ChosenPort -ne $FrontendPort) {
        Write-Host "Port $FrontendPort unavailable; using $ChosenPort. Existing browser data is preserved." -ForegroundColor Yellow
    }
    $FrontendPort = [int]$ChosenPort
    # Keep the frontend attached to the launcher console as well.
    $frontend = "Set-Location '$Root\web'; `$env:DEEPTUTOR_FRONTEND_PORT_LOCKED='1'; npm run dev -- --hostname 0.0.0.0 --port $FrontendPort"
    $FrontendProcess = Start-Process powershell -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-Command',$frontend -WorkingDirectory $Root -NoNewWindow -PassThru
}

$FrontendUrl = "http://localhost:$FrontendPort"
$FrontendLogs = @("$LogDir\frontend.out.log", "$LogDir\frontend.err.log", "$Root\web\.next\dev\logs\next-development.log")
Wait-StartupService -Name 'Frontend' -Uri "http://127.0.0.1:$FrontendPort/campus" -ExpectedText 'ailearning' -Process $null -Logs $FrontendLogs
New-Item -ItemType Directory -Force (Split-Path $PortRecord) | Out-Null
@{port=$FrontendPort} | ConvertTo-Json | Set-Content -Encoding UTF8 $PortRecord
Start-Process "$FrontendUrl/admin/commercial"
Write-Host ""
Write-Host "ailearning is ready." -ForegroundColor Green
Write-Host "Admin: $FrontendUrl/admin/commercial"
Write-Host "Organization: $FrontendUrl/organization"
Write-Host "Campus: $FrontendUrl/campus-admin"
Write-Host "Student: $FrontendUrl/student/login"
Write-Host "Logs: $LogDir"
Write-Host "Closing this terminal will stop processes started by this launcher." -ForegroundColor Yellow
Write-Host "服务正在运行，按 Ctrl+C 或关闭此窗口即可停止。" -ForegroundColor Green
try {
    while ($true) {
        Start-Sleep -Seconds 2
        if (!(Test-PortListening $BackendPort) -or !(Test-PortListening $FrontendPort)) {
            Write-Host "检测到服务已停止，请查看 $LogDir" -ForegroundColor Red
            break
        }
    }
}
finally {
    if ($BackendProcess -and !$BackendProcess.HasExited) {
        Stop-Process -Id $BackendProcess.Id -Force -ErrorAction SilentlyContinue
    }
    if ($FrontendProcess -and !$FrontendProcess.HasExited) {
        Stop-Process -Id $FrontendProcess.Id -Force -ErrorAction SilentlyContinue
    }
}
