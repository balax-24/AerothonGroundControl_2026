<#
  Deploy (or update) the AeroTHON GCS on the Raspberry Pi, step by step, with clear failure reports.

  Double-click Deploy-GCS.cmd, or run:
      powershell -ExecutionPolicy Bypass -File Deploy-GCS.ps1 [-PiHost 192.168.0.42] [-PiUser ignite] [-SshPort 22]
  Check only (no changes on the Pi):  Deploy-GCS.ps1 -CheckOnly   (Test-Pi.cmd does this)

  If a step fails, nothing is claimed: the window shows which step failed (name resolution, TCP connection,
  SSH authentication, file transfer, dependency installation, service startup or health check), saves a
  diagnostic report, and offers: Retry, wait-and-retry, change the Pi address, open the laptop GCS (offline),
  open the simulator, copy the report. The laptop GCS never depends on the Pi.

  Security: host keys are always verified by ssh (never disabled or auto-accepted); no passwords or keys
  are stored or printed; the GCS token is only written to gcs_url.txt (git-ignored).
#>
param(
    [string]$PiHost,
    [string]$PiUser,
    [int]$SshPort = 0,
    [int]$GcsPort = 0,
    [switch]$SkipCameraNetwork,
    [switch]$CheckOnly,
    [switch]$NonInteractive,   # for automated tests: no menu, no prompts, key login only
    [switch]$NoLocalFallback
)
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "GcsCommon.ps1")

$gcsDir = $script:GcsDir
$cfg = Get-GcsSettings
if ($PiHost) { $cfg.PiHost = $PiHost.Trim() }
if ($PiUser) { $cfg.PiUser = $PiUser.Trim() }
if ($SshPort) { $cfg.SshPort = $SshPort }
if ($GcsPort) { $cfg.GcsPort = $GcsPort }

$logDir = Join-Path $gcsDir "deploy_logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$script:Steps = New-Object System.Collections.ArrayList
$script:LaptopStarted = $false

function Write-Step([string]$name) { Write-Host ""; Write-Host "== $name" -ForegroundColor Cyan }
function Add-Result([string]$step, [string]$status, [string]$detail, $code = $null, [string]$output = "") {
    $tail = ""
    if ($output) { $lines = $output -split "`n"; $tail = ($lines | Select-Object -Last 40) -join "`n" }
    [void]$script:Steps.Add([pscustomobject]@{ Time = (Get-Date).ToString("HH:mm:ss"); Step = $step; Status = $status; Code = $code; Detail = $detail; Output = $tail })
    $color = @{ OK = "Green"; FAILED = "Red"; WARNING = "Yellow"; SKIPPED = "DarkGray" }[$status]
    Write-Host ("   [{0}] {1}{2}" -f $status, $detail, $(if ($null -ne $code) { " (exit code $code)" } else { "" })) -ForegroundColor $color
}
function Fail([string]$step, [string]$category, [string]$detail, [string]$hint, $code = $null, [string]$output = "") {
    Add-Result $step "FAILED" $detail $code $output
    return [pscustomobject]@{ Ok = $false; Step = $step; Category = $category; Detail = $detail; Hint = $hint; Code = $code }
}

function Get-SshArgs([string]$connectHost, [switch]$Scp) {
    $a = @()
    if ($Scp) { $a += @("-P", "$($cfg.SshPort)") } else { $a += @("-p", "$($cfg.SshPort)") }
    $a += @("-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=5", "-o", "ServerAliveCountMax=4")
    # Connecting by the resolved IP while checking the host key saved for the hostname: verification still happens.
    if ($connectHost -ne $cfg.PiHost) { $a += @("-o", "HostKeyAlias=$($cfg.PiHost)") }
    return $a
}

function Invoke-Deploy {
    $piHost = $cfg.PiHost
    Write-Host "AeroTHON GCS $(if ($CheckOnly) { 'connection check' } else { 'deploy' }) -> $($cfg.PiUser)@$piHost (SSH port $($cfg.SshPort), GCS port $($cfg.GcsPort))" -ForegroundColor White

    # 1. inputs and local tools ------------------------------------------------------------
    Write-Step "1/8 Settings and local tools"
    foreach ($e in @((Test-ValidHost $piHost), (Test-ValidUser $cfg.PiUser), (Test-ValidPort $cfg.SshPort), (Test-ValidPort $cfg.GcsPort))) {
        if ($e) { return Fail "settings" "settings" $e "Choose [S] to enter the Pi hostname or IP address." }
    }
    foreach ($tool in @("ssh", "scp", "tar")) {
        if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) {
            return Fail "settings" "local tools" "$tool was not found on this laptop" "Install the Windows 'OpenSSH Client' optional feature (Settings > Apps > Optional features)."
        }
    }
    if (-not $CheckOnly -and -not (Test-Path (Join-Path $gcsDir "frontend\dist\index.html"))) {
        return Fail "settings" "local files" "frontend\dist is missing" "Rebuild the frontend (README > Development) or re-copy the GCS folder."
    }
    Add-Result "settings" "OK" "Settings valid; ssh, scp and tar available"

    # 2. name resolution ---------------------------------------------------------------------
    Write-Step "2/8 Name resolution ($piHost)"
    $res = Resolve-PiHost $piHost
    if (-not $res.Ok) {
        $hint = "Check the laptop and Pi are both on TP-Link_4530 and the Pi is powered. If they are, this laptop cannot resolve '.local' names: choose [S] and enter the Pi's IP address (on the Pi: hostname -I, or look in the router's client list)."
        return Fail "name resolution" "name resolution" $res.Error $hint
    }
    Add-Result "name resolution" "OK" "$piHost -> $($res.Addresses -join ', ')"

    # 3. TCP + SSH banner (IPv4 first, every address tried) -------------------------------------
    Write-Step "3/8 TCP connection to SSH port $($cfg.SshPort)"
    $connectHost = $null
    $errs = @()
    $anyRefused = $false
    foreach ($ip in $res.Addresses) {
        $t = Test-SshPort $ip $cfg.SshPort
        if ($t.Ok -and $t.Banner -like "SSH-*") { $connectHost = $ip; Add-Result "tcp" "OK" "$ip answered: $($t.Banner)"; break }
        if ($t.Ok) { $errs += "${ip}: port open but no SSH banner"; continue }
        if ($t.Refused) { $anyRefused = $true }
        $errs += "${ip}: $($t.Error)"
    }
    if (-not $connectHost) {
        if ($anyRefused) {
            return Fail "tcp" "TCP connection (refused)" ($errs -join "; ") "The Pi is on the network but SSH is off. On the Pi: sudo systemctl enable --now ssh"
        }
        $v6only = -not ($res.Addresses | Where-Object { $_ -notmatch ':' })
        $hint = "No answer from the Pi on port $($cfg.SshPort). Check power and Wi-Fi."
        if ($v6only) { $hint += " The name resolved only to IPv6 addresses; enter the Pi's IPv4 address with [S]." }
        return Fail "tcp" "TCP connection (timeout)" ($errs -join "; ") $hint
    }

    # 4. SSH authentication ------------------------------------------------------------------------
    Write-Step "4/8 SSH login as $($cfg.PiUser)"
    $target = "$($cfg.PiUser)@$connectHost"
    $sshArgs = Get-SshArgs $connectHost
    $probe = Invoke-Native "ssh" ($sshArgs + @("-o", "BatchMode=yes", $target, "echo AEROTHON_SSH_OK"))
    $auth = ""
    if ($probe.Code -eq 0 -and $probe.Output -match "AEROTHON_SSH_OK") {
        $auth = "SSH key"
    } else {
        $f = Get-SshFailure $probe.Output $probe.Code
        $needsHuman = $f.Category -eq "SSH authentication" -or $f.Category -eq "host key not trusted"
        if (-not $needsHuman) { return Fail "ssh login" $f.Category "Key login check failed: $($f.Category)" $f.Hint $probe.Code $probe.Output }
        if ($NonInteractive -or $CheckOnly) {
            $msg = if ($f.Category -eq "host key not trusted") { "Host key not trusted yet (needs an interactive first login)" } else { "No SSH key login for this laptop (password login not tested in this mode)" }
            if ($CheckOnly -and -not $NonInteractive) { Add-Result "ssh login" "WARNING" $msg $probe.Code } else { return Fail "ssh login" $f.Category $msg $f.Hint $probe.Code $probe.Output }
            $auth = "not tested"
        } else {
            Write-Host "   No SSH key login for this laptop. ssh will now ask for the Pi password" -ForegroundColor Yellow
            Write-Host "   (and, the first time, to confirm the Pi's host key fingerprint: answer yes only if it is your Pi)." -ForegroundColor Yellow
            $inter = Invoke-Native "ssh" ($sshArgs + @($target, "echo AEROTHON_SSH_OK")) -Interactive
            if ($inter.Code -ne 0 -or $inter.Output -notmatch "AEROTHON_SSH_OK") {
                return Fail "ssh login" "SSH authentication" "Password login failed or was cancelled" "Check the user name ($($cfg.PiUser)) and the Pi password. Change the user with [S]." $inter.Code
            }
            $auth = "password"
        }
    }
    if ($auth -ne "not tested") { Add-Result "ssh login" "OK" "Logged in with $auth" }

    if ($CheckOnly) {
        Write-Step "Health check of the GCS service already on the Pi"
        $h = Test-GcsHealth $connectHost $cfg.GcsPort
        if ($h.Ok) { Add-Result "health" "OK" "GCS $($h.Version) answering in $($h.Mode) mode on port $($cfg.GcsPort)" }
        else { return Fail "health" "service not answering" "GCS service on the Pi is not answering: $($h.Error)" "Deploy it (Deploy-GCS.cmd) or on the Pi: sudo systemctl status aerothon-gcs" }
        return [pscustomobject]@{ Ok = $true; Step = "check"; Category = ""; Detail = "Pi reachable"; Hint = ""; Code = 0; Connect = $connectHost }
    }

    # 5. pack ------------------------------------------------------------------------------------
    Write-Step "5/8 Packing the GCS folder"
    $parent = Split-Path $gcsDir -Parent
    $gcsName = Split-Path $gcsDir -Leaf
    $tgz = Join-Path ([System.IO.Path]::GetTempPath()) "aerothon_gcs.tgz"
    if (Test-Path $tgz) { Remove-Item $tgz }
    $pack = Invoke-Native "tar" @("-czf", $tgz, "-C", $parent,
        "--exclude=$gcsName/frontend/node_modules", "--exclude=$gcsName/data", "--exclude=$gcsName/data-sim", "--exclude=$gcsName/data-laptop",
        "--exclude=$gcsName/.env", "--exclude=$gcsName/.venv", "--exclude=__pycache__", "--exclude=$gcsName/gcs_url.txt",
        "--exclude=$gcsName/deploy_logs", "--exclude=$gcsName/deploy.settings.json", "--exclude=$gcsName/.git", $gcsName)
    if ($pack.Code -ne 0) { return Fail "pack" "local packing" "tar failed" "See the tar output in the report." $pack.Code $pack.Output }
    Add-Result "pack" "OK" ("{0:N1} MB archive" -f ((Get-Item $tgz).Length / 1MB))

    # 6. file transfer -----------------------------------------------------------------------------
    Write-Step "6/8 Copying to the Pi"
    $scpHost = if ($connectHost.Contains(":")) { "[$connectHost]" } else { $connectHost }
    # Console mode so the password prompt and progress are visible; failures are classified by exit code.
    $copy = Invoke-Native "scp" ((Get-SshArgs $connectHost -Scp) + @("--", $tgz, "$($cfg.PiUser)@${scpHost}:aerothon_gcs.tgz")) -Console:($auth -eq "password")
    if ($copy.Code -ne 0) {
        $f = Get-SshFailure $copy.Output $copy.Code
        return Fail "file transfer" "file transfer" "scp failed ($($f.Category))" "$($f.Hint) Also check free space on the Pi: df -h" $copy.Code $copy.Output
    }
    Add-Result "file transfer" "OK" "Copied to ~/aerothon_gcs.tgz on the Pi"

    # 7. install + service start (one session; distinct exit codes tell the steps apart) ------------
    Write-Step "7/8 Installing and starting the service on the Pi (may ask for the sudo password)"
    Write-Host "   The old camera panel (pi_manual.py) also opens the flight-controller port, so it is stopped first."
    $remote = "pkill -f '[p]ython3 -u pi_manual.py' && echo 'Stopped pi_manual.py' || echo 'pi_manual.py was not running'; " +
              "mkdir -p ~/aerothon_gcs && tar -xzf ~/aerothon_gcs.tgz -C ~/aerothon_gcs --strip-components=1 || exit 11; rm -f ~/aerothon_gcs.tgz; " +
              "bash ~/aerothon_gcs/scripts/install_pi.sh || exit 12; " +
              "sudo systemctl restart aerothon-gcs || exit 20; sleep 2; systemctl is-active --quiet aerothon-gcs || exit 21; exit 0"
    $inst = Invoke-Native "ssh" ((Get-SshArgs $connectHost) + @("-t", $target, $remote)) -Console
    switch ($inst.Code) {
        0 { Add-Result "install" "OK" "Installed; aerothon-gcs service is active" }
        11 { return Fail "install" "file transfer" "Unpacking on the Pi failed" "Check free space on the Pi (df -h) and retry." 11 }
        12 { return Fail "install" "dependency installation" "install_pi.sh failed (Python or system packages, or the sudo password was refused)" "The Pi needs internet for the first install (pip/apt). See the messages above, then retry." 12 }
        20 { return Fail "install" "service startup" "systemctl restart aerothon-gcs failed" "On the Pi: sudo systemctl status aerothon-gcs ; journalctl -u aerothon-gcs -n 80" 20 }
        21 { return Fail "install" "service startup" "The service started but did not stay running" "On the Pi: journalctl -u aerothon-gcs -n 80 (often a Python error or a busy port)" 21 }
        default {
            $f = Get-SshFailure $inst.Output $inst.Code
            return Fail "install" $f.Category "Remote install session failed ($($f.Category))" $f.Hint $inst.Code
        }
    }

    if (-not $SkipCameraNetwork) {
        # Same camera-Ethernet setup as Start-Aerothon.ps1 (SIYI A8 Mini on 192.168.144.x). Not fatal.
        $eth = Invoke-Native "ssh" ((Get-SshArgs $connectHost) + @($target, "nmcli -g IP4.ADDRESS device show eth0")) -Interactive
        if ($eth.Code -eq 0 -and ($eth.Output -split "`n") -contains "192.168.144.10/24") {
            Add-Result "camera network" "OK" "Pi camera Ethernet is 192.168.144.10"
        } else {
            Write-Host "   Setting the Pi camera Ethernet address (Wi-Fi stays the default route)."
            $remoteNet = "sudo -v && printf '%s\n' 'network:' '  version: 2' '  ethernets:' '    eth0:' '      dhcp4: false' '      dhcp6: false' '      addresses: [192.168.144.10/24]' '      optional: true' | sudo tee /etc/netplan/99-aerothon-camera.yaml >/dev/null && sudo chmod 600 /etc/netplan/99-aerothon-camera.yaml && sudo netplan generate && sudo netplan apply"
            $net = Invoke-Native "ssh" ((Get-SshArgs $connectHost) + @("-t", $target, $remoteNet)) -Console
            if ($net.Code -eq 0) { Add-Result "camera network" "OK" "Camera Ethernet set to 192.168.144.10" }
            else { Add-Result "camera network" "WARNING" "Could not set the camera Ethernet address; video may be unavailable (telemetry is unaffected)" $net.Code }
            for ($i = 0; $i -lt 20; $i++) { if ((Test-SshPort $connectHost $cfg.SshPort 2000).Ok) { break }; Start-Sleep -Seconds 1 }
        }
    }

    # 8. health check: success is only claimed if the service answers -----------------------------
    Write-Step "8/8 Health check http://${connectHost}:$($cfg.GcsPort)/api/health"
    $h = $null
    for ($i = 0; $i -lt 30; $i++) {
        $h = Test-GcsHealth $connectHost $cfg.GcsPort 2
        if ($h.Ok) { break }
        Start-Sleep -Seconds 1
    }
    if (-not $h.Ok) {
        return Fail "health" "service startup" "The service is installed but /api/health did not answer within 30 s: $($h.Error)" "On the Pi: journalctl -u aerothon-gcs -n 80 --no-pager"
    }
    Add-Result "health" "OK" "GCS $($h.Version) answering in $($h.Mode) mode (role $($h.Role))"

    # The token stays out of the console and logs: it only goes into gcs_url.txt.
    $tok = Invoke-Native "ssh" ((Get-SshArgs $connectHost) + @($target, "grep -E '^GCS_TOKEN=' ~/aerothon_gcs/.env | cut -d= -f2-")) -Interactive
    $token = "$($tok.Output)".Trim()
    $urlHost = if ($connectHost.Contains(":")) { "[$connectHost]" } else { $connectHost }
    $url = "http://${urlHost}:$($cfg.GcsPort)/"
    if ($tok.Code -eq 0 -and $token) { $url = "$url`?token=$token" } else { Add-Result "token" "WARNING" "Could not read GCS_TOKEN; open the GCS and add ?token=... from ~/aerothon_gcs/.env" $tok.Code }
    [System.IO.File]::WriteAllText((Join-Path $gcsDir "gcs_url.txt"), $url)
    return [pscustomobject]@{ Ok = $true; Step = "done"; Category = ""; Detail = "Deployed"; Hint = ""; Code = 0; Connect = $connectHost }
}

function Write-Report($result) {
    $path = Join-Path $logDir ("deploy-{0}.txt" -f (Get-Date -Format "yyyyMMdd-HHmmss"))
    $lines = @("AeroTHON GCS deploy report  $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')",
        "Target: $($cfg.PiUser)@$($cfg.PiHost)  SSH port $($cfg.SshPort)  GCS port $($cfg.GcsPort)",
        "Laptop: $([System.Environment]::OSVersion.VersionString)  PowerShell $($PSVersionTable.PSVersion)",
        "Result: $(if ($result.Ok) { 'SUCCESS' } else { "FAILED at '$($result.Step)' ($($result.Category))" })", "")
    if (-not $result.Ok) { $lines += @("What failed: $($result.Detail)", "What to do:  $($result.Hint)", "") }
    $lines += "Steps:"
    foreach ($s in $script:Steps) {
        $lines += ("  {0} {1,-16} {2,-8} {3}{4}" -f $s.Time, $s.Step, $s.Status, $s.Detail, $(if ($null -ne $s.Code) { " (exit $($s.Code))" } else { "" }))
        if ($s.Output) { $lines += ($s.Output -split "`n" | ForEach-Object { "      | $_" }) }
    }
    $h = $cfg.PiHost
    $lines += @("", "Commands to run by hand (PowerShell on the laptop):",
        "  Resolve-DnsName $h", "  ping -4 $h", "  Test-NetConnection $h -Port $($cfg.SshPort)",
        "  ssh -p $($cfg.SshPort) $($cfg.PiUser)@$h", "On the Pi (keyboard + screen, or once SSH works):",
        "  hostname -I        (its IP address, to enter with [S])", "  sudo systemctl enable --now ssh",
        "  sudo systemctl status aerothon-gcs --no-pager ; journalctl -u aerothon-gcs -n 80 --no-pager",
        "Avoid password prompts with an SSH key (run once on the laptop):",
        "  ssh-keygen -t ed25519   then   type `$env:USERPROFILE\.ssh\id_ed25519.pub | ssh $($cfg.PiUser)@$h `"mkdir -p ~/.ssh && cat >> ~/.ssh/authorized_keys`"")
    $text = $lines -join "`r`n"
    [System.IO.File]::WriteAllText($path, $text)
    return [pscustomobject]@{ Path = $path; Text = $text }
}

function Start-LaptopGcs([string]$mode) {
    $script:LaptopStarted = $true
    $launcher = Join-Path $PSScriptRoot "Run-GCS-Laptop.ps1"
    $argLine = "-NoExit -ExecutionPolicy Bypass -File `"$launcher`" -Mode $mode -PiHost $($cfg.PiHost) -SshPort $($cfg.SshPort) -GcsPort $($cfg.GcsPort)"
    try {
        Start-Process -FilePath "powershell.exe" -ArgumentList $argLine | Out-Null
        Write-Host "   Opened the laptop GCS ($mode) in a new window. It keeps checking the Pi and shows Retry there." -ForegroundColor Green
    } catch { Write-Host "   Could not open the laptop GCS: $($_.Exception.Message). Run scripts\Run-GCS-Laptop.cmd" -ForegroundColor Red }
}

function Wait-ForPi {
    # Re-check name resolution + SSH port with backoff until it answers or a key is pressed.
    $delay = 2
    Write-Host "Waiting for $($cfg.PiHost):$($cfg.SshPort). Press any key to stop waiting." -ForegroundColor Yellow
    while ($true) {
        $r = Resolve-PiHost $cfg.PiHost 4000
        $ok = $false
        if ($r.Ok) { foreach ($ip in $r.Addresses) { if ((Test-SshPort $ip $cfg.SshPort 3000).Ok) { $ok = $true; break } } }
        $stamp = (Get-Date).ToString("HH:mm:ss")
        if ($ok) { Write-Host "   $stamp Pi answers on port $($cfg.SshPort)." -ForegroundColor Green; return $true }
        $why = if ($r.Ok) { "no answer on port $($cfg.SshPort)" } else { $r.Error }
        $wait = [math]::Round($delay * (0.75 + (Get-Random -Maximum 50) / 100.0), 1)
        Write-Host "   $stamp not reachable ($why). Next check in $wait s"
        $until = (Get-Date).AddSeconds($wait)
        while ((Get-Date) -lt $until) {
            try { if ([Console]::KeyAvailable) { [void][Console]::ReadKey($true); return $false } } catch { }
            Start-Sleep -Milliseconds 200
        }
        $delay = [math]::Min(30, $delay * 2)
    }
}

# ------------------------------------------------------------------------------------------- main loop
while ($true) {
    $script:Steps.Clear()
    $result = $null
    try { $result = Invoke-Deploy }
    catch { $result = Fail "unexpected" "script error" $_.Exception.Message "Copy the report and send it to the team." }
    $report = Write-Report $result

    if ($result.Ok) {
        Write-Host ""
        if ($CheckOnly) {
            Write-Host "Pi check passed: reachable, SSH works, GCS service answering." -ForegroundColor Green
        } else {
            Write-Host "Deploy finished and verified: the GCS on the Pi answered its health check." -ForegroundColor Green
            Write-Host "The address with the access token is saved in gcs_url.txt (keep it private). scripts\Open-GCS.cmd opens it again."
            if (-not $NonInteractive) { Start-Process ([System.IO.File]::ReadAllText((Join-Path $gcsDir "gcs_url.txt"))) }
        }
        Write-Host "Report: $($report.Path)"
        if (-not $NonInteractive) { Read-Host "Press Enter to close this window" | Out-Null }
        exit 0
    }

    Write-Host ""
    Write-Host "Deploy stopped at step '$($result.Step)': $($result.Category)" -ForegroundColor Red
    Write-Host "  $($result.Detail)" -ForegroundColor Red
    Write-Host "  What to do: $($result.Hint)" -ForegroundColor Yellow
    Write-Host "  Nothing was claimed as deployed. Report saved: $($report.Path)"
    if ($NonInteractive) { exit 2 }

    $network = @("name resolution", "TCP connection (refused)", "TCP connection (timeout)") -contains $result.Category
    if ($network -and -not $NoLocalFallback -and -not $script:LaptopStarted) {
        Write-Host ""
        Write-Host "The Pi is not reachable. Your laptop GCS still works (planning, saved missions, logs, Pi status with Retry)." -ForegroundColor Green
        Start-LaptopGcs "offline"
    }
    while ($true) {
        Write-Host ""
        Write-Host "[R] Retry now   [W] Wait for the Pi and retry automatically   [S] Connection settings (Pi hostname/IP, user, ports)"
        Write-Host "[L] Open laptop GCS (offline)   [D] Demo: laptop simulator   [C] Copy diagnostic report   [Q] Quit"
        $k = (Read-Host "Choose").Trim().ToUpper()
        if ($k -eq "R") { break }
        if ($k -eq "W") { if (Wait-ForPi) { break } else { continue } }
        if ($k -eq "S") {
            $nh = (Read-Host "Pi hostname or IP [$($cfg.PiHost)]").Trim()
            if ($nh) { $e = Test-ValidHost $nh; if ($e) { Write-Host "   $e" -ForegroundColor Red; continue }; $cfg.PiHost = $nh }
            $nu = (Read-Host "Pi user [$($cfg.PiUser)]").Trim()
            if ($nu) { $e = Test-ValidUser $nu; if ($e) { Write-Host "   $e" -ForegroundColor Red; continue }; $cfg.PiUser = $nu }
            $np = (Read-Host "SSH port [$($cfg.SshPort)]").Trim()
            if ($np) { $e = Test-ValidPort $np; if ($e) { Write-Host "   $e" -ForegroundColor Red; continue }; $cfg.SshPort = [int]$np }
            $ng = (Read-Host "Pi GCS port [$($cfg.GcsPort)]").Trim()
            if ($ng) { $e = Test-ValidPort $ng; if ($e) { Write-Host "   $e" -ForegroundColor Red; continue }; $cfg.GcsPort = [int]$ng }
            Save-GcsSettings $cfg
            Write-Host "   Saved to deploy.settings.json. Choose [R] to retry with $($cfg.PiUser)@$($cfg.PiHost)." -ForegroundColor Green
            continue
        }
        if ($k -eq "L") { Start-LaptopGcs "offline"; continue }
        if ($k -eq "D") { Start-LaptopGcs "sim"; continue }
        if ($k -eq "C") {
            try { Set-Clipboard -Value $report.Text; Write-Host "   Report copied to the clipboard." -ForegroundColor Green }
            catch { Write-Host "   Clipboard unavailable. The report is at $($report.Path)" -ForegroundColor Yellow }
            continue
        }
        if ($k -eq "Q") { exit 1 }
    }
}
