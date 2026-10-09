# Shared by the launcher and its smoke tests; compatible with Windows PowerShell 5.1.
function Get-StartupResponse([string]$Uri, [int]$TimeoutMs = 15000) {
    $Response = $null
    $Reader = $null
    try {
        $Request = [System.Net.HttpWebRequest]::Create($Uri)
        $Request.Proxy = $null
        $Request.Timeout = $TimeoutMs
        $Request.ReadWriteTimeout = $TimeoutMs
        $Response = $Request.GetResponse()
        $Reader = New-Object System.IO.StreamReader($Response.GetResponseStream())
        return @{ Status = [int]$Response.StatusCode; Body = $Reader.ReadToEnd() }
    } finally {
        if ($null -ne $Reader) { $Reader.Dispose() }
        if ($null -ne $Response) { $Response.Close() }
    }
}

function Wait-StartupService {
    param([string]$Name, [string]$Uri, [string]$ExpectedText,
          [System.Diagnostics.Process]$Process, [string[]]$Logs = @(), [int]$WaitSeconds = 120)
    $Deadline = [DateTime]::UtcNow.AddSeconds($WaitSeconds)
    $LastFailure = 'service did not respond'
    while ([DateTime]::UtcNow -lt $Deadline) {
        if ($null -ne $Process) {
            $Process.Refresh()
            if ($Process.HasExited) { $LastFailure = "进程已退出，退出码 $($Process.ExitCode)"; break }
        }
        try {
            $Probe = Get-StartupResponse -Uri $Uri
            if ($Probe.Status -eq 200 -and $Probe.Body.Contains($ExpectedText)) { return }
            $LastFailure = 'the port returned an unexpected response'
        } catch { $LastFailure = $_.Exception.Message }
        Write-Host ("{0} starting, please wait..." -f $Name) -ForegroundColor DarkGray
        Start-Sleep -Seconds 1
    }
    foreach ($Log in $Logs) {
        if (Test-Path -LiteralPath $Log) {
            Write-Host "Log: $Log" -ForegroundColor Yellow
            Get-Content -LiteralPath $Log -Tail 12 -Encoding UTF8 | ForEach-Object { Write-Host $_ }
        }
    }
    throw ("{0} is not ready: {1}. Check: {2}" -f $Name, $LastFailure, $Uri)
}

function Find-ProjectFrontendPort([string]$WebRoot) {
    $WorkerPath = Join-Path $WebRoot 'node_modules\next\dist\server\lib\start-server.js'
    $Workers = @(Get-CimInstance Win32_Process -Filter "Name='node.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine.IndexOf($WorkerPath, [StringComparison]::OrdinalIgnoreCase) -ge 0 })
    foreach ($Worker in $Workers) {
        $Listener = Get-NetTCPConnection -State Listen -OwningProcess $Worker.ProcessId -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($null -ne $Listener) { return [int]$Listener.LocalPort }
    }
    return $null
}
