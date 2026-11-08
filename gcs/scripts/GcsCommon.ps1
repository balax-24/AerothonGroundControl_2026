<#
  Shared helpers for the AeroTHON GCS laptop scripts (Windows PowerShell 5.1 and PowerShell 7).
  No credentials are stored or printed: SSH asks for the Pi password itself, and the GCS token is
  only written to gcs_url.txt (git-ignored).
#>
Set-StrictMode -Version 2

$script:GcsDir = Split-Path $PSScriptRoot -Parent
$script:SettingsPath = Join-Path $script:GcsDir "deploy.settings.json"

function Get-GcsSettings {
    $s = [ordered]@{ PiHost = "ignite.local"; PiUser = "ignite"; SshPort = 22; GcsPort = 8000 }
    if (Test-Path -LiteralPath $script:SettingsPath) {
        try {
            $j = Get-Content -LiteralPath $script:SettingsPath -Raw | ConvertFrom-Json
            foreach ($k in @("PiHost", "PiUser", "SshPort", "GcsPort")) {
                if ($j.PSObject.Properties[$k] -and $j.$k) { $s[$k] = $j.$k }
            }
        } catch { Write-Warning "Ignoring unreadable $($script:SettingsPath): $($_.Exception.Message)" }
    }
    $s.SshPort = [int]$s.SshPort
    $s.GcsPort = [int]$s.GcsPort
    return $s
}

function Save-GcsSettings($s) {
    ([pscustomobject]$s | ConvertTo-Json) | Set-Content -LiteralPath $script:SettingsPath -Encoding UTF8
}

# Returns $null when valid, otherwise a short reason. Never guesses an address.
function Test-ValidHost([string]$h) {
    $h = "$h".Trim()
    if (-not $h) { return "The Pi hostname or IP is empty" }
    if ($h -match '^[0-9.]+$') {
        $parts = $h.Split('.')
        if ($parts.Count -ne 4) { return "'$h' is not a valid IPv4 address" }
        foreach ($p in $parts) { if ($p -eq "" -or [int]$p -gt 255) { return "'$h' is not a valid IPv4 address" } }
        return $null
    }
    if ($h.Contains(":")) {
        $ip = $null
        if ([System.Net.IPAddress]::TryParse($h.Trim('[', ']'), [ref]$ip)) { return $null }
        return "'$h' is not a valid IPv6 address"
    }
    if ($h -match '^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.?$') { return $null }
    return "'$h' is not a valid hostname or IP address"
}

function Test-ValidUser([string]$u) {
    if ("$u" -match '^[a-z_][a-z0-9_-]{0,31}$') { return $null }
    return "'$u' is not a valid Linux user name"
}

function Test-ValidPort($p) {
    $n = 0
    if (-not [int]::TryParse("$p", [ref]$n) -or $n -lt 1 -or $n -gt 65535) { return "Port must be 1-65535" }
    return $null
}

function Test-IsIpLiteral([string]$h) {
    $ip = $null
    return ($h -match '^[0-9.]+$' -or $h.Contains(":")) -and [System.Net.IPAddress]::TryParse($h.Trim('[', ']'), [ref]$ip)
}

# Name resolution with a timeout. IPv4 addresses first (the old scripts used ssh -4 for a reason).
function Resolve-PiHost([string]$h, [int]$TimeoutMs = 6000) {
    if (Test-IsIpLiteral $h) { return [pscustomobject]@{ Ok = $true; Addresses = @($h.Trim('[', ']')); Error = "" } }
    try {
        $task = [System.Net.Dns]::GetHostAddressesAsync($h)
        if (-not $task.Wait($TimeoutMs)) {
            return [pscustomobject]@{ Ok = $false; Addresses = @(); Error = "Name lookup for $h took longer than $([int]($TimeoutMs / 1000)) s" }
        }
        $v4 = @($task.Result | Where-Object { $_.AddressFamily -eq 'InterNetwork' } | ForEach-Object { $_.ToString() })
        $v6 = @($task.Result | Where-Object { $_.AddressFamily -eq 'InterNetworkV6' } | ForEach-Object { $_.ToString() })
        $all = @($v4 + $v6)
        if ($all.Count -eq 0) { return [pscustomobject]@{ Ok = $false; Addresses = @(); Error = "$h resolved to no addresses" } }
        return [pscustomobject]@{ Ok = $true; Addresses = $all; Error = "" }
    } catch {
        $e = $_.Exception
        while ($e.InnerException) { $e = $e.InnerException }
        return [pscustomobject]@{ Ok = $false; Addresses = @(); Error = "Could not resolve ${h}: $($e.Message)" }
    }
}

# TCP connect with a timeout, then read the SSH banner (proves an SSH server answers; no login).
function Test-SshPort([string]$ip, [int]$port, [int]$TimeoutMs = 5000) {
    $client = $null
    try {
        $addr = [System.Net.IPAddress]::Parse($ip.Trim('[', ']'))
        $client = New-Object System.Net.Sockets.TcpClient($addr.AddressFamily)
        $task = $client.ConnectAsync($addr, $port)
        if (-not $task.Wait($TimeoutMs)) { return [pscustomobject]@{ Ok = $false; Refused = $false; Banner = ""; Error = "no answer within $([int]($TimeoutMs / 1000)) s" } }
        $stream = $client.GetStream()
        $stream.ReadTimeout = 4000
        $buf = New-Object byte[] 255
        $banner = ""
        try { $n = $stream.Read($buf, 0, $buf.Length); $banner = [System.Text.Encoding]::ASCII.GetString($buf, 0, $n).Split("`r`n")[0] } catch { $banner = "" }
        return [pscustomobject]@{ Ok = $true; Refused = $false; Banner = $banner; Error = "" }
    } catch {
        $e = $_.Exception
        while ($e.InnerException) { $e = $e.InnerException }
        $refused = ($e -is [System.Net.Sockets.SocketException]) -and ($e.SocketErrorCode -eq 'ConnectionRefused')
        return [pscustomobject]@{ Ok = $false; Refused = $refused; Banner = ""; Error = $e.Message }
    } finally {
        if ($client) { $client.Dispose() }
    }
}

# Quote arguments for a process command line (Windows argv rules; .NET on Linux parses the same way).
function ConvertTo-ArgString([string[]]$ArgList) {
    $q = foreach ($a in $ArgList) {
        if ($a -eq "") { '""' }
        elseif ($a -notmatch '[\s"]') { $a }
        else { '"' + (($a -replace '(\\*)"', '$1$1\"') -replace '(\\+)$', '$1$1') + '"' }
    }
    return ($q -join " ")
}

# Run a native program and return its exit code.
#   default      capture stdout+stderr (no prompts possible)
#   -Interactive password / host-key prompts go to the console; stdout is captured
#   -Console     nothing captured: everything (pip progress, sudo prompts on the Pi) shows live
function Invoke-Native([string]$Exe, [string[]]$ArgList, [switch]$Interactive, [switch]$Console) {
    $old = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        if ($Console) {
            # A child process that writes straight to this console: prompts without a trailing newline
            # (sudo, ssh passwords) show immediately and none of the output leaks into the return value.
            $psi = New-Object System.Diagnostics.ProcessStartInfo
            $psi.FileName = (Get-Command $Exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
            $psi.Arguments = ConvertTo-ArgString $ArgList
            $psi.UseShellExecute = $false
            $p = [System.Diagnostics.Process]::Start($psi)
            $p.WaitForExit()
            $out = @()
            $code = $p.ExitCode
            $p.Dispose()
            return [pscustomobject]@{ Code = $code; Output = "" }
        } elseif ($Interactive) {
            $out = & $Exe @ArgList | ForEach-Object { "$_" }
        } else {
            $out = & $Exe @ArgList 2>&1 | ForEach-Object { "$_" }
        }
        $code = $LASTEXITCODE
    } catch {
        $out = @("$($_.Exception.Message)")
        $code = -1
    } finally {
        $ErrorActionPreference = $old
    }
    return [pscustomobject]@{ Code = $code; Output = (@($out) -join "`n") }
}

# Turn ssh/scp output + exit code into a plain explanation.
function Get-SshFailure([string]$text, [int]$code) {
    $t = "$text"
    if ($t -match 'REMOTE HOST IDENTIFICATION HAS CHANGED') {
        return [pscustomobject]@{ Category = "host key changed"; Hint = "The Pi's SSH key is different from the one this laptop trusted. If the Pi was re-imaged this is expected: check, then remove the old key with: ssh-keygen -R <host>. If not, stop and investigate." }
    }
    if ($t -match 'Host key verification failed') {
        return [pscustomobject]@{ Category = "host key not trusted"; Hint = "This laptop has not trusted the Pi's SSH key yet. Run the deploy interactively and answer 'yes' only if the fingerprint is your Pi's." }
    }
    if ($t -match 'Could not resolve hostname|Name or service not known|No such host is known') {
        return [pscustomobject]@{ Category = "name resolution"; Hint = "The hostname did not resolve. Use the Pi's IP address (on the Pi: hostname -I)." }
    }
    if ($t -match 'Connection refused') {
        return [pscustomobject]@{ Category = "TCP connection (refused)"; Hint = "The Pi answered but SSH is not running. On the Pi: sudo systemctl enable --now ssh" }
    }
    if ($t -match 'timed out|No route to host|Network is unreachable|Connection timed out') {
        return [pscustomobject]@{ Category = "TCP connection (timeout)"; Hint = "No answer from the Pi. Check it is powered and on the same Wi-Fi (TP-Link_4530)." }
    }
    if ($t -match 'dest open|failed to upload|No space left|Disk quota|Read-only file system') {
        return [pscustomobject]@{ Category = "remote file write"; Hint = "Logged in, but the file could not be written on the Pi (permissions or disk full). On the Pi: df -h ~ ; ls -la ~" }
    }
    if ($t -match 'Permission denied|Too many authentication failures|Authentication failed') {
        return [pscustomobject]@{ Category = "SSH authentication"; Hint = "Login was refused: wrong user name or password, or no SSH key set up for this laptop." }
    }
    if ($t -match 'subsystem request failed') {
        return [pscustomobject]@{ Category = "SFTP unavailable"; Hint = "The Pi's SSH server has no SFTP subsystem, which newer scp needs. On the Pi: sudo apt install --reinstall openssh-sftp-server" }
    }
    if ($t -match 'kex_exchange_identification|Connection closed by|Connection reset') {
        return [pscustomobject]@{ Category = "SSH handshake"; Hint = "The SSH server closed the connection during setup. The Pi may be overloaded or still booting." }
    }
    if ($code -eq 255) {
        return [pscustomobject]@{ Category = "SSH connection"; Hint = "ssh exited with 255 (connection-level failure). See the output above." }
    }
    return [pscustomobject]@{ Category = "remote command"; Hint = "The command on the Pi failed with exit code $code. See the output above." }
}

function Test-GcsHealth([string]$hostOrIp, [int]$port, [int]$TimeoutSec = 3) {
    $h = $hostOrIp
    if ($h.Contains(":") -and -not $h.StartsWith("[")) { $h = "[$h]" }
    try {
        $r = Invoke-WebRequest -Uri "http://${h}:${port}/api/health" -TimeoutSec $TimeoutSec -UseBasicParsing
        $j = $r.Content | ConvertFrom-Json
        return [pscustomobject]@{ Ok = [bool]$j.ok; Mode = "$($j.mode)"; Role = "$($j.role)"; Version = "$($j.version)"; Error = "" }
    } catch {
        return [pscustomobject]@{ Ok = $false; Mode = ""; Role = ""; Version = ""; Error = $_.Exception.Message }
    }
}
