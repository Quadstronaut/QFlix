#!/usr/bin/env pwsh
# test-tunnel-lib.ps1 - the tunnel watchdog logic (FR-WS-03), no SSH and no host.
# Runs on Windows PowerShell 5.1 and PowerShell 7 (Linux CI). ASCII only.

Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

$Script:Pass = 0
$Script:Fail = 0
$Script:Failures = @()

function Assert-True {
    param([bool]$Cond, [string]$Name)
    if ($Cond) { $Script:Pass++; Write-Host "  PASS  $Name" }
    else { $Script:Fail++; $Script:Failures += $Name; Write-Host "  FAIL  $Name" }
}
function Assert-Equal {
    param($Expected, $Actual, [string]$Name)
    Assert-True ($Expected -eq $Actual) "$Name (expected '$Expected', got '$Actual')"
}
function Test-Case {
    param([string]$Name, [scriptblock]$Block)
    Write-Host ""
    Write-Host "[$Name]"
    try { & $Block }
    catch {
        $Script:Fail++
        $Script:Failures += "$Name (exception): $($_.Exception.Message)"
        Write-Host "  EXCEPTION $($_.Exception.Message)"
    }
}

$repoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$libPath  = Join-Path $repoRoot 'scripts/local/tunnel-lib.ps1'
if (-not (Test-Path $libPath)) {
    Write-Host "ERROR: tracked library missing at $libPath"
    exit 1
}
. $libPath

$tmp = Join-Path ([IO.Path]::GetTempPath()) ('tunnel-lib-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $tmp | Out-Null

Test-Case 'check interval: 30 s for the first 10 minutes, then 300 s' {
    Assert-Equal 30  (Get-TunnelCheckInterval -RunningSec 0)    'at start'
    Assert-Equal 30  (Get-TunnelCheckInterval -RunningSec 599)  'at 599 s'
    Assert-Equal 300 (Get-TunnelCheckInterval -RunningSec 600)  'at 600 s'
    Assert-Equal 300 (Get-TunnelCheckInterval -RunningSec 9000) 'much later'
}

Test-Case 'restart is due when ssh ended, or port closed and older than 45 s' {
    Assert-True (Test-TunnelRestartDue -PortOpen $false -ProcessExited $true -ProcessAgeSec 1) 'ended, young'
    Assert-True (Test-TunnelRestartDue -PortOpen $true -ProcessExited $true -ProcessAgeSec 100) 'ended, port held by another'
    Assert-True (-not (Test-TunnelRestartDue -PortOpen $false -ProcessExited $false -ProcessAgeSec 45)) 'closed, 45 s'
    Assert-True (Test-TunnelRestartDue -PortOpen $false -ProcessExited $false -ProcessAgeSec 46) 'closed, 46 s'
    Assert-True (-not (Test-TunnelRestartDue -PortOpen $true -ProcessExited $false -ProcessAgeSec 9000)) 'open'
}

Test-Case 'ssh arguments' {
    $a = @(Get-TunnelSshArgs -SshHost 'the-box' -Forwards @('1:127.0.0.1:1', '2:127.0.0.1:2'))
    $line = $a -join ' '
    foreach ($o in 'ExitOnForwardFailure=no', 'ServerAliveInterval=30', 'ServerAliveCountMax=3',
                   'StrictHostKeyChecking=accept-new', 'BatchMode=yes', 'ConnectTimeout=15') {
        Assert-True $line.Contains("-o $o") "option $o"
    }
    Assert-Equal '-N' $a[0] 'no remote command'
    Assert-True $line.Contains('-L 1:127.0.0.1:1 -L 2:127.0.0.1:2') 'forwards'
    Assert-Equal 'the-box' $a[$a.Count - 1] 'host last'
}

Test-Case 'log: time stamp, append, cap' {
    $log = Join-Path $tmp 'cap/tunnel.log'
    Add-TunnelLog -Path $log -Text 'first'
    Add-TunnelLog -Path $log -Text 'second'
    $lines = @(Get-Content $log)
    Assert-Equal 2 $lines.Count 'two lines'
    Assert-True ($lines[0] -match '^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d first$') 'stamped'
    foreach ($i in 1..100) { Add-TunnelLog -Path $log -Text ("line $i " + ('x' * 40)) -MaxBytes 1000 }
    Assert-True ((Get-Item $log).Length -le 1000) 'stays within the cap'
    $lines = @(Get-Content $log)
    Assert-True ($lines[$lines.Count - 1].Contains('line 100 ')) 'newest kept'
    Assert-True ($lines[0] -match '^\d{4}-') 'starts on a whole line'
    Add-TunnelLog -Path $log -Text ('y' * 5000) -MaxBytes 1000
    Assert-True ((Get-Item $log).Length -le 1000) 'one oversized entry is cut too'
}

Test-Case 'log that cannot be written is ignored' {
    Add-TunnelLog -Path $tmp -Text 'a directory, not a file'
    Assert-True $true 'no error'
}

Test-Case 'the library holds no host name' {
    $text = [IO.File]::ReadAllText($libPath)
    Assert-True ($text -notmatch '[\w-]+\.(cc|com|net|org|app|dev|io|me)\b') 'no domain name'
    Assert-True ($text -notmatch '[\w.-]+@[\w-]+') 'no user at host'
    Assert-True ($text -notmatch '[^\x00-\x7F]') 'ASCII only'
}

Test-Case 'a real start captures error output' {
    $err = Join-Path $tmp 'real.err'
    $shell = (Get-Process -Id $PID).Path
    $p = Start-TunnelProcess -FilePath $shell -ErrorFile $err -ArgumentList @(
        '-NoProfile', '-Command', "[Console]::Error.WriteLine('boom')")
    Assert-True ($p.WaitForExit(60000)) 'ended'
    Assert-True ([IO.File]::ReadAllText($err).Contains('boom')) 'stderr in the file'
}

# The loop, with a fake clock, process and probe. Wait-Tunnel ends the endless
# loop by throwing, which also exercises the clean-up in finally.
function Invoke-FakeWatch {
    param([string]$LogDir, [double]$StopAt, [double]$DiesAfter, [switch]$Exits, [int]$FailStarts = 0)

    $st = @{ Now = 1000.0; Starts = @(); Stops = 0; Sweeps = 0; Failed = 0; Current = $null }
    function Get-TunnelNow { $st.Now }
    function Wait-Tunnel {
        param($Seconds)
        $st.Now += $Seconds
        if ($Exits -and $st.Starts.Count -eq 1 -and $st.Now - $st.Starts[0] -ge $DiesAfter) {
            $st.Current.HasExited = $true
        }
        if ($st.Now - 1000.0 -gt $StopAt) { throw 'stop-test' }
    }
    function Start-TunnelProcess {
        param($FilePath, $ArgumentList, $ErrorFile)
        if ($st.Failed -lt $FailStarts) { $st.Failed++; throw 'no ssh' }
        [IO.File]::WriteAllText($ErrorFile, "ssh error $($st.Starts.Count + 1)`n")
        $st.Starts += $st.Now
        $st.Current = [pscustomobject]@{ Id = $st.Starts.Count; HasExited = $false }
        $st.Current
    }
    function Stop-TunnelProcess {
        param($Process)
        if ($Process -and -not $Process.HasExited) { $st.Stops++; $Process.HasExited = $true }
    }
    function Stop-StaleTunnels { param($SshHost, $ProbePort) $st.Sweeps++ }
    function Test-TunnelPort {
        param($Port)
        -not ($st.Starts.Count -eq 1 -and $st.Now - $st.Starts[0] -ge $DiesAfter)
    }

    try {
        Invoke-TunnelWatch -SshHost 'the-box' -Forwards @('1:127.0.0.1:1') -ProbePort 1 -LogDir $LogDir -SshExe 'fake-ssh'
    } catch {
        if ($_.Exception.Message -ne 'stop-test') { throw }
    }
    $st
}

Test-Case 'loop restarts a tunnel that dies 50 s after its start within 90 s' {
    $dir = Join-Path $tmp 'loop'
    $st = Invoke-FakeWatch -LogDir $dir -StopAt 1200 -DiesAfter 50
    Assert-Equal 2 $st.Starts.Count 'one restart'
    Assert-True ($st.Starts[1] - $st.Starts[0] -le 90) 'restarted in time'
    Assert-Equal 2 $st.Stops 'old ssh stopped, and the last one at the end'
    Assert-True ($st.Sweeps -ge 2) 'stale ssh swept'
    $log = [IO.File]::ReadAllText((Join-Path $dir 'tunnel.log'))
    Assert-Equal 2 ([regex]::Matches($log, 'start ssh').Count) 'each start logged'
    Assert-True ($log.Contains('ssh error 1')) 'error output kept across the restart'
    Assert-True ($log.Contains('ssh error 2')) 'error output kept at the end'
}

Test-Case 'loop restarts an ended ssh at the next check' {
    $st = Invoke-FakeWatch -LogDir (Join-Path $tmp 'exit') -StopAt 200 -DiesAfter 10 -Exits
    Assert-Equal 2 $st.Starts.Count 'one restart'
    Assert-Equal 30 ($st.Starts[1] - $st.Starts[0]) 'at the first check'
}

Test-Case 'loop survives a start that fails' {
    $dir = Join-Path $tmp 'fail'
    $st = Invoke-FakeWatch -LogDir $dir -StopAt 200 -DiesAfter 100000 -FailStarts 2
    Assert-Equal 1 $st.Starts.Count 'started on the third try'
    Assert-True ([IO.File]::ReadAllText((Join-Path $dir 'tunnel.log')).Contains('no ssh')) 'reason logged'
}

Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue

Write-Host ""
Write-Host "PASS: $Script:Pass  FAIL: $Script:Fail"
if ($Script:Fail -gt 0) {
    $Script:Failures | ForEach-Object { Write-Host "  - $_" }
    exit 1
}
exit 0
