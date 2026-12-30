# tunnel-lib.ps1 - watchdog logic for the workstation SSH tunnel (FR-WS-03).
#
# Holds no host name and no port list: the untracked launcher dot-sources this
# file and calls Invoke-TunnelWatch. Dot-sourcing only defines functions.
# Runs on Windows PowerShell 5.1 and PowerShell 7. ASCII only.

function Get-TunnelCheckInterval {
    param([double]$RunningSec)
    if ($RunningSec -lt 600) { return 30 }
    return 300
}

function Test-TunnelRestartDue {
    param([bool]$PortOpen, [bool]$ProcessExited, [double]$ProcessAgeSec)
    return ($ProcessExited -or ((-not $PortOpen) -and ($ProcessAgeSec -gt 45)))
}

function Get-TunnelSshArgs {
    param([string]$SshHost, [string[]]$Forwards)
    $sshArgs = @(
        '-N',
        '-o', 'ExitOnForwardFailure=no',
        '-o', 'ServerAliveInterval=30',
        '-o', 'ServerAliveCountMax=3',
        '-o', 'StrictHostKeyChecking=accept-new',
        '-o', 'BatchMode=yes',
        '-o', 'ConnectTimeout=15'
    )
    foreach ($f in $Forwards) { $sshArgs += @('-L', $f) }
    $sshArgs += $SshHost
    return $sshArgs
}

function Add-TunnelLog {
    param([string]$Path, [string]$Text, [int]$MaxBytes = 1048576)
    # A log that cannot be written is skipped: the tunnel matters more.
    try {
        $dir = Split-Path -Parent $Path
        if ($dir -and -not (Test-Path -LiteralPath $dir)) {
            New-Item -ItemType Directory -Path $dir -Force | Out-Null
        }
        $stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        [IO.File]::AppendAllText($Path, "$stamp $Text`n")
        $bytes = [IO.File]::ReadAllBytes($Path)
        if ($bytes.Length -le $MaxBytes) { return }
        # Keep the newest half, from the next whole line when there is one.
        $from = $bytes.Length - [int][Math]::Floor($MaxBytes / 2)
        $eol = [Array]::IndexOf($bytes, [byte]10, $from - 1)
        if ($eol -ge 0 -and $eol -lt $bytes.Length - 1) { $from = $eol + 1 }
        $keep = New-Object byte[] ($bytes.Length - $from)
        [Array]::Copy($bytes, $from, $keep, 0, $keep.Length)
        [IO.File]::WriteAllBytes($Path, $keep)
    } catch {
        Write-Verbose "tunnel log not written: $($_.Exception.Message)"
    }
}

# Seconds on a clock that does not jump when the system time is corrected.
function Get-TunnelNow {
    return [Diagnostics.Stopwatch]::GetTimestamp() / [Diagnostics.Stopwatch]::Frequency
}

function Wait-Tunnel {
    param([int]$Seconds)
    Start-Sleep -Seconds $Seconds
}

function Test-TunnelPort {
    param([int]$Port)
    $c = New-Object Net.Sockets.TcpClient
    try {
        $t = $c.ConnectAsync('127.0.0.1', $Port)
        if ($t.Wait(1000)) { return $c.Connected }
        return $false
    } catch { return $false } finally { $c.Close() }
}

# Start-Process empties ErrorFile, so save its content before calling this.
function Start-TunnelProcess {
    param([string]$FilePath, [string[]]$ArgumentList, [string]$ErrorFile)
    $p = @{
        FilePath              = $FilePath
        ArgumentList          = $ArgumentList
        RedirectStandardError = $ErrorFile
        PassThru              = $true
    }
    if ($env:OS -eq 'Windows_NT') { $p['WindowStyle'] = 'Hidden' }
    return Start-Process @p
}

function Stop-TunnelProcess {
    param($Process)
    if (-not $Process -or $Process.HasExited) { return }
    try {
        Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue
        # Wait, so that the error file is released before it is read.
        $null = $Process.WaitForExit(5000)
    } catch {
        Write-Verbose "stop failed: $($_.Exception.Message)"
    }
}

# Only ssh processes of this tunnel: same host and same probe-port forward.
function Stop-StaleTunnels {
    param([string]$SshHost, [int]$ProbePort)
    if (-not (Get-Command Get-CimInstance -ErrorAction SilentlyContinue)) { return }
    $forward = "${ProbePort}:127.0.0.1:${ProbePort}"
    Get-CimInstance Win32_Process -Filter "Name = 'ssh.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -and
            $_.CommandLine.Contains($SshHost) -and
            $_.CommandLine.Contains($forward)
        } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
}

# Move what ssh wrote to its error file into the capped log.
function Save-TunnelError {
    param([string]$ErrorFile, [string]$LogPath)
    try {
        if (-not (Test-Path -LiteralPath $ErrorFile)) { return }
        $text = "$([IO.File]::ReadAllText($ErrorFile))".Trim()
        if ($text) { Add-TunnelLog -Path $LogPath -Text "ssh: $text" }
        Remove-Item -LiteralPath $ErrorFile -Force
    } catch {
        Write-Verbose "ssh error file not saved: $($_.Exception.Message)"
    }
}

# Checks the tunnel until the watchdog is ended, then stops its ssh process.
function Invoke-TunnelWatch {
    param(
        [Parameter(Mandatory = $true)][string]$SshHost,
        [Parameter(Mandatory = $true)][string[]]$Forwards,
        [Parameter(Mandatory = $true)][int]$ProbePort,
        [string]$LogDir,
        [string]$SshExe
    )
    if (-not $LogDir) { $LogDir = Join-Path $env:LOCALAPPDATA 'QFlix\tunnel' }
    if (-not $SshExe) { $SshExe = "$env:WINDIR\System32\OpenSSH\ssh.exe" }
    $logPath = Join-Path $LogDir 'tunnel.log'
    $errFile = Join-Path $LogDir 'ssh-stderr.txt'
    try { New-Item -ItemType Directory -Path $LogDir -Force | Out-Null }
    catch { Write-Verbose "no log directory: $($_.Exception.Message)" }

    $sshArgs = Get-TunnelSshArgs -SshHost $SshHost -Forwards $Forwards
    $child = $null
    $childStart = 0.0
    $watchStart = Get-TunnelNow
    $due = $true
    try {
        while ($true) {
            if ($due) {
                Stop-TunnelProcess -Process $child
                $child = $null
                Stop-StaleTunnels -SshHost $SshHost -ProbePort $ProbePort
                Save-TunnelError -ErrorFile $errFile -LogPath $logPath
                Add-TunnelLog -Path $logPath -Text 'start ssh'
                $childStart = Get-TunnelNow
                try {
                    $child = Start-TunnelProcess -FilePath $SshExe -ArgumentList $sshArgs -ErrorFile $errFile
                } catch {
                    # No child counts as ended, so the next check tries again.
                    Add-TunnelLog -Path $logPath -Text "start failed: $($_.Exception.Message)"
                }
            }
            Wait-Tunnel -Seconds (Get-TunnelCheckInterval -RunningSec ((Get-TunnelNow) - $watchStart))
            $exited = (-not $child) -or $child.HasExited
            $open = (-not $exited) -and (Test-TunnelPort -Port $ProbePort)
            $due = Test-TunnelRestartDue -PortOpen $open -ProcessExited $exited -ProcessAgeSec ((Get-TunnelNow) - $childStart)
        }
    }
    finally {
        Stop-TunnelProcess -Process $child
        Stop-StaleTunnels -SshHost $SshHost -ProbePort $ProbePort
        Save-TunnelError -ErrorFile $errFile -LogPath $logPath
    }
}
