<#
.SYNOPSIS
  Windows-side client for CTF pwn challenges behind a `nc host:port` gateway that gates each run
  with a proof-of-work, (optionally) a credential/token, and then asks you to deliver an exploit.

.DESCRIPTION
  Written for the common "launch-gated kernel/pwn" shape: you connect over a VPN to a gateway that
  (1) makes you solve a PoW, (2) may ask for a per-team credential (e.g. a platform token), (3) asks
  whether to launch, then (4) takes your exploit by one of several mechanisms and boots a VM that runs
  it. The script drives all of that automatically and, crucially, waits for the ACTUAL next prompt
  keyword at each step instead of guessing from a silent gap -- a short network stall must never be
  mistaken for "nothing more to send, so dump the exploit now" (that bug corrupts the credential step).

  Exploit-delivery modes it recognises and handles, in priority order:
    - "exploit url" / "url"      -> serves the exploit over HTTP from -ServeBindIP:-ServePort and sends
                                    that URL (with a random path part; any other path gets 404, so
                                    other teams on the VPN cannot download it); when the gateway then drops you into a shell with the file
                                    already downloaded, auto-runs it (-RunCmd).
    - "gzip"/"gunzip"/"compressed" -> sends gzip+base64 of the exploit on one line.
    - "size ... bytes/first"     -> sends the byte length, then the raw bytes.
    - "base64"                   -> sends base64 of the raw exploit on one line.
    - a bare shell prompt (`~ $`, `/ #`, BusyBox) -> uploads via chunked base64-over-echo, then runs it.
    - anything else              -> hands control to you (manual pass-through) with !raw/!b64/!url/... helpers.

  Secrets: a credential is read ONLY from an environment variable you name (-CredEnvVar); its value is
  never written to the log or echoed -- every occurrence is redacted. The script never reads a token
  from a file. PoW solving shells out to Python if present (fast), else a built-in PowerShell solver.

.NOTES
  Reusable kit helper. No challenge-specific paths or hosts are baked in; pass them as parameters.
  Only the user submits flags -- this prints a flag candidate, it never submits anything.

.EXAMPLE
  # Gateway with a 6-hex-zero PoW and a platform token in $env:PLAT_TOKEN, exploit delivered by URL:
  $env:PLAT_TOKEN = '...'   # set in the SAME shell, never pasted where it is logged
  .\remote_pwn_gateway.ps1 -HostName 10.0.0.5 -Port 31337 -ExploitPath .\exploit `
      -PowPrefixRegex 'Prefix:\s*(\S+)' -PowZeroHexChars 6 `
      -CredPromptRegex 'token' -CredEnvVar PLAT_TOKEN `
      -ServeBindIP 10.0.0.9 -ServePort 8899
#>
param(
    [Parameter(Mandatory = $true)] [string]$HostName,
    [Parameter(Mandatory = $true)] [int]$Port,
    [Parameter(Mandatory = $true)] [string]$ExploitPath,
    [string]$ExploitGzPath = "",                 # optional pre-made gzip; built in memory if omitted
    [string]$LogPath = "",

    # --- proof of work (set -PowPrefixRegex to '' to skip PoW) ---
    [string]$PowPrefixRegex = 'Prefix:\s*(\S+)', # capture group 1 = the PoW prefix string
    [int]$PowZeroHexChars = 6,                    # SHA256(prefix + decimal_answer) must start with N hex 0s
    [string]$PowSolverPy = "",                    # optional external solver; "<prefix>" is passed as argv[1]

    # --- optional credential/token step ---
    [string]$CredPromptRegex = "",                # e.g. 'token'; empty = no credential step
    [string]$CredEnvVar = "",                     # env var holding the credential (value never logged)

    # --- optional yes/no launch gate ---
    [string]$ConfirmPromptRegex = '\(y/n\)',
    [string]$ConfirmReply = 'y',

    # --- self-hosted HTTP server for the "exploit url" mode ---
    [string]$ServeBindIP = "",                    # auto-detected from a VPN adapter if empty
    [string]$ServeAdapterRegex = 'wireguard|wg|vpn|tun|tap',
    [int]$ServePort = 8899,
    [string]$ServeFileName = "exploit",           # URL path element; the file is served as this name

    # --- what to run once the exploit is on the box (shell/url modes) ---
    [string]$RunCmd = 'chmod +x /tmp/{0}; /tmp/{0}',  # {0} = ServeFileName
    [switch]$NonInteractive                       # self-tests only: never calls Read-Host
)

$ErrorActionPreference = 'Stop'
if ([string]::IsNullOrEmpty($LogPath)) {
    $LogPath = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) ("remote_log_" + (Get-Date -Format "yyyyMMdd_HHmmss") + ".txt")
}
if (-not (Test-Path $ExploitPath)) { Write-Output "[!] FATAL: exploit not found: '$ExploitPath'"; exit 1 }
$exploitBytes = [System.IO.File]::ReadAllBytes($ExploitPath)
if ($ExploitGzPath -and (Test-Path $ExploitGzPath)) {
    $gzBytes = [System.IO.File]::ReadAllBytes($ExploitGzPath)
} else {
    $ms = New-Object System.IO.MemoryStream
    $gz = New-Object System.IO.Compression.GzipStream($ms, [System.IO.Compression.CompressionLevel]::Optimal)
    $gz.Write($exploitBytes, 0, $exploitBytes.Length); $gz.Close()
    $gzBytes = $ms.ToArray()
}

# ---------- logging with secret redaction ----------
$script:log = New-Object System.Text.StringBuilder
$script:secretToRedact = $null
# any "word{...}" counts as a candidate, whatever the event's prefix is
$FlagPattern = '[A-Za-z0-9_]{3,}\{[^\s}]*\}'
function Redact($s) {
    if ($script:secretToRedact -and $s) { return $s.Replace($script:secretToRedact, "[REDACTED]") }
    return $s
}
# Console, not the pipeline: a function that logs and returns a value must not return the log line
function Log($s) { $r = Redact $s; [void]$script:log.AppendLine($r); [Console]::WriteLine($r) }
function Flush-Log { $script:log.ToString() | Out-File -FilePath $LogPath -Encoding utf8 }

# ---------- HTTP server for the "exploit url" mode ----------
if ([string]::IsNullOrEmpty($ServeBindIP)) {
    $a = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
         Where-Object { $_.InterfaceAlias -match $ServeAdapterRegex } | Select-Object -First 1
    if ($a) { $ServeBindIP = $a.IPAddress }
}
$serveJob = $null
$exploitUrl = $null
if ($ServeBindIP) {
    $urlPath = "/$([guid]::NewGuid().ToString('N'))/$ServeFileName"
    $serveJob = Start-Job -ScriptBlock {
        param($BindIP, $Port, $Bytes, $UrlPath)
        $l = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Parse($BindIP), $Port)
        $l.Start()
        while ($true) {
            # AcceptTcpClient blocks inside .NET and can hang Stop-Job, so wait for a client first
            if (-not $l.Pending()) { Start-Sleep -Milliseconds 100; continue }
            $c = $l.AcceptTcpClient(); $s = $c.GetStream(); $s.ReadTimeout = 3000
            $b = New-Object byte[] 4096; $n = 0
            try { $n = $s.Read($b, 0, $b.Length) } catch [System.IO.IOException] { $n = 0 }
            $request = [System.Text.Encoding]::ASCII.GetString($b, 0, $n)
            if ($request.StartsWith("GET $UrlPath ")) { $body = $Bytes; $status = '200 OK' }
            else { $body = New-Object byte[] 0; $status = '404 Not Found' }
            $h = "HTTP/1.1 $status`r`nContent-Type: application/octet-stream`r`nContent-Length: $($body.Length)`r`nConnection: close`r`n`r`n"
            $hb = [System.Text.Encoding]::ASCII.GetBytes($h)
            $s.Write($hb, 0, $hb.Length); $s.Write($body, 0, $body.Length); $s.Flush()
            Start-Sleep -Milliseconds 200; $c.Close()
        }
    } -ArgumentList $ServeBindIP, $ServePort, $exploitBytes, $urlPath
    Start-Sleep -Milliseconds 400
    $exploitUrl = "http://$ServeBindIP`:$ServePort$urlPath"
    Log "[*] exploit HTTP server on $exploitUrl (job $($serveJob.Id))"
} else {
    Log "[!] no VPN adapter matched /$ServeAdapterRegex/ and -ServeBindIP not given; 'exploit url' mode disabled"
}

# ---------- PoW ----------
function Invoke-ExternalPow([string]$prefix) {
    foreach ($py in @('python3', 'python')) {
        try {
            $out = & $py -I $PowSolverPy $prefix 2>&1
            foreach ($ln in $out) { if ($ln -match '^\s*(?:answer:\s*)?(\d+)\s*$') { return [int64]$Matches[1] } }
        } catch { Log "[*] PoW solver with $py failed: $($_.Exception.Message)" }
    }
    return $null
}

function Find-PowAnswer([string]$prefix) {
    $need = $PowZeroHexChars
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $pb = [System.Text.Encoding]::ASCII.GetBytes($prefix)
    for ($i = 0L; ; $i++) {
        $nb = [System.Text.Encoding]::ASCII.GetBytes([string]$i)
        $buf = New-Object byte[] ($pb.Length + $nb.Length)
        [Array]::Copy($pb, 0, $buf, 0, $pb.Length); [Array]::Copy($nb, 0, $buf, $pb.Length, $nb.Length)
        $hex = [BitConverter]::ToString($sha.ComputeHash($buf)).Replace('-', '').Substring(0, $need)
        if ($hex -eq ('0' * $need)) { return $i }
    }
}

function Solve-Pow([string]$prefix) {
    if ($PowSolverPy -and (Test-Path $PowSolverPy)) {
        $answer = Invoke-ExternalPow $prefix
        if ($null -ne $answer) { return $answer }
    }
    return Find-PowAnswer $prefix
}

# ---------- IO ----------
function Read-Until($stream, [string[]]$patterns, [int]$maxMs = 25000, [int]$pollMs = 150) {
    # Read until one of $patterns matches, or $maxMs elapses. Never gives up on a mere quiet gap.
    $buf = New-Object byte[] 65536; $all = New-Object System.Text.StringBuilder
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    while ($sw.ElapsedMilliseconds -lt $maxMs) {
        if ($stream.DataAvailable) {
            $n = $stream.Read($buf, 0, $buf.Length)
            if ($n -gt 0) { [void]$all.Append([System.Text.Encoding]::ASCII.GetString($buf, 0, $n)) }
            $t = $all.ToString()
            foreach ($p in $patterns) { if ($p -and $t -match $p) { return $t } }
        } else { Start-Sleep -Milliseconds $pollMs }
    }
    return $all.ToString()
}
function Read-Quiet($stream, [int]$quietMs = 1200, [int]$maxMs = 15000) {
    $buf = New-Object byte[] 65536; $all = New-Object System.Text.StringBuilder
    $sw = [System.Diagnostics.Stopwatch]::StartNew(); $last = [System.Diagnostics.Stopwatch]::StartNew()
    while ($sw.ElapsedMilliseconds -lt $maxMs) {
        if ($stream.DataAvailable) {
            $n = $stream.Read($buf, 0, $buf.Length)
            if ($n -gt 0) { [void]$all.Append([System.Text.Encoding]::ASCII.GetString($buf, 0, $n)); $last.Restart() }
        } elseif ($last.ElapsedMilliseconds -gt $quietMs) { break } else { Start-Sleep -Milliseconds 100 }
    }
    return $all.ToString()
}
function Send-Line($stream, [string]$s) {
    $w = New-Object System.IO.StreamWriter($stream); $w.NewLine = "`n"; $w.AutoFlush = $true; $w.WriteLine($s)
}
function Send-Raw($stream, [byte[]]$b) { $stream.Write($b, 0, $b.Length); $stream.Flush() }

$script:autoRan = $false; $script:autoUrl = $false
function Maybe-Auto($stream, [string]$text) {
    if (-not $script:autoUrl -and $exploitUrl -and $text -match '(?i)exploit\s*url|input your.*url') {
        Log "[*] (late) url prompt -> sending $exploitUrl"; Send-Line $stream $exploitUrl; $script:autoUrl = $true; return $true
    }
    if (-not $script:autoRan -and ($text -match '[~#$]\s*$' -or $text -match '(?m)^\s*/\s*#\s*$' -or $text -match 'BusyBox|cttyhack')) {
        $cmd = ($RunCmd -f $ServeFileName)
        Log "[*] shell prompt -> auto-run: $cmd"; Send-Line $stream $cmd; $script:autoRan = $true; return $true
    }
    return $false
}

function Upload-ViaShell($stream, [byte[]]$gz) {
    $b64 = [Convert]::ToBase64String($gz)
    Send-Line $stream ("rm -f /tmp/e.b64 /tmp/e.gz /tmp/{0}" -f $ServeFileName)
    Start-Sleep -Milliseconds 200; [void](Read-Quiet $stream 300 1500)
    for ($i = 0; $i -lt $b64.Length; $i += 700) {
        $c = $b64.Substring($i, [Math]::Min(700, $b64.Length - $i))
        Send-Line $stream "echo '$c' >> /tmp/e.b64"; Start-Sleep -Milliseconds 120; [void](Read-Quiet $stream 150 800)
    }
    Send-Line $stream "base64 -d /tmp/e.b64 > /tmp/e.gz && gunzip -f /tmp/e.gz && mv /tmp/e /tmp/$ServeFileName 2>/dev/null; wc -c < /tmp/$ServeFileName"
    Log (Read-Quiet $stream 2000 8000)
    Send-Line $stream ($RunCmd -f $ServeFileName); $script:autoRan = $true
}

function Send-Reply($stream, [string]$line) {
    switch -regex ($line) {
        '^!raw$'   { Send-Raw $stream $exploitBytes; Log "[*] sent raw ($($exploitBytes.Length))" }
        '^!b64$'   { Send-Line $stream ([Convert]::ToBase64String($exploitBytes)); Log "[*] sent base64" }
        '^!gzb64$' { Send-Line $stream ([Convert]::ToBase64String($gzBytes)); Log "[*] sent gzip+base64" }
        '^!len$'   { Send-Line $stream ([string]$exploitBytes.Length); Log "[*] sent length" }
        '^!url$'   { if ($exploitUrl) { Send-Line $stream $exploitUrl; Log "[*] sent url $exploitUrl" } else { Log "[!] no url server" } }
        '^!shell$' { Upload-ViaShell $stream $gzBytes }
        default    { Send-Line $stream $line; Log "[*] sent literal line" }
    }
}

function Manual-Passthrough($stream, $client) {
    Log "=== MANUAL PASS-THROUGH (helpers: !raw !b64 !gzb64 !len !url !shell !quit) ==="
    while ($true) {
        $r = Read-Quiet $stream 800 3000
        if ($r.Length -gt 0) { Log "--- server ---"; Log $r }
        if ($r -match $FlagPattern) { Log "[*] FLAG CANDIDATE: $($Matches[0])"; return }
        if (-not $client.Connected) { Log "[!] closed by remote"; return }
        if (Maybe-Auto $stream $r) { continue }
        if ($NonInteractive) { Log "[*] NonInteractive: ending pass-through"; return }
        $line = Read-Host "reply (or !raw/!b64/!gzb64/!len/!url/!shell/!quit)"
        if ($line -eq '!quit') { return }
        Send-Reply $stream $line
    }
}

# ============================================================
Log "=== connect $(Get-Date -Format 'HH:mm:ss') to $HostName`:$Port ==="
$client = New-Object System.Net.Sockets.TcpClient; $client.ReceiveTimeout = 25000
try {
try { $client.Connect($HostName, $Port); $stream = $client.GetStream() }
catch { Log "[!] FATAL connect: $($_.Exception.Message)"; exit 1 }
Log "[*] exploit: $($exploitBytes.Length) raw / $($gzBytes.Length) gzip"

$buf = Read-Quiet $stream 1500 10000
Log "--- banner ---"; Log $buf

# 1) PoW
if ($PowPrefixRegex -and $buf -match $PowPrefixRegex) {
    $prefix = $Matches[1]
    $ans = Solve-Pow $prefix
    Log "[*] PoW prefix=$prefix answer=$ans"
    Send-Line $stream $ans
    $buf = Read-Until $stream @($CredPromptRegex, $ConfirmPromptRegex, '(?i)exploit\s*url', '(?i)wrong|invalid|incorrect|fail') 25000
    Log "--- after PoW ---"; Log $buf
}

# 2) credential
if ($CredPromptRegex -and $buf -match $CredPromptRegex) {
    if (-not $CredEnvVar -or -not (Test-Path "env:$CredEnvVar") -or [string]::IsNullOrEmpty((Get-Item "env:$CredEnvVar").Value)) {
        Log "[!] gateway asked for a credential but env:$CredEnvVar is not set -- stopping"
        exit 1
    }
    $cred = (Get-Item "env:$CredEnvVar").Value
    $script:secretToRedact = $cred
    Log "[*] sending credential from `$env:$CredEnvVar (value never logged)"
    Send-Line $stream $cred
    $buf = Read-Until $stream @($ConfirmPromptRegex, '(?i)exploit\s*url', '(?i)success|verify', '(?i)wrong|invalid|fail') 25000
    Log "--- after credential ---"; Log $buf
}

# 3) launch confirm
if ($ConfirmPromptRegex -and $buf -match $ConfirmPromptRegex) {
    Log "[*] confirm prompt -> '$ConfirmReply'"; Send-Line $stream $ConfirmReply
    $buf = Read-Until $stream @('(?i)exploit\s*url', '(?i)gzip|gunzip|compressed', '(?i)size.*(bytes|first)', '(?i)base64', '[~#$]\s*$') 25000
    Log "--- after confirm ---"; Log $buf
}

# 4) delivery dispatch
$sent = $false
if ($exploitUrl -and $buf -match '(?i)exploit\s*url|input your.*url') {
    Log "[*] url mode -> $exploitUrl"; Send-Line $stream $exploitUrl; $script:autoUrl = $true; $sent = $true
} elseif ($buf -match '(?i)gzip|gunzip|compressed') {
    Log "[*] gzip mode"; Send-Line $stream ([Convert]::ToBase64String($gzBytes)); $sent = $true
} elseif ($buf -match '(?i)size.*(bytes|first)') {
    Log "[*] size-prefixed mode"; Send-Line $stream ([string]$exploitBytes.Length); Send-Raw $stream $exploitBytes; $sent = $true
} elseif ($buf -match '(?i)base64') {
    Log "[*] base64 mode"; Send-Line $stream ([Convert]::ToBase64String($exploitBytes)); $sent = $true
} elseif ($buf -match '[~#$]\s*$' -or $buf -match '(?m)^\s*/\s*#\s*$' -or $buf -match 'BusyBox|cttyhack') {
    Log "[*] bare shell mode"; Upload-ViaShell $stream $gzBytes; $sent = $true
}
# NOTE: intentionally NO "server is quiet -> blindly send bytes" fallback. That heuristic fires on
# ordinary network lag and dumps the exploit mid-protocol. Fall through to Manual-Passthrough instead.

if (-not $sent) {
    Manual-Passthrough $stream $client
} else {
    $r2 = Read-Quiet $stream 3000 20000; Log "--- after delivery ---"; Log $r2
    if (Maybe-Auto $stream $r2) { $r2 += (Read-Quiet $stream 2000 8000) }
    $r3 = Read-Quiet $stream 4000 45000; Log "--- extended wait ---"; Log $r3
    if (Maybe-Auto $stream $r3) { $r3 += (Read-Quiet $stream 3000 20000); Log "--- after auto-run ---"; Log $r3 }
    $all = $buf + $r2 + $r3
    if ($all -match $FlagPattern) { Log "[*] FLAG CANDIDATE: $($Matches[0])" }
    else { Manual-Passthrough $stream $client }
}
} finally {
    # also reached on an error or a dropped connection
    Log "=== saved log to $LogPath ==="
    Flush-Log
    if ($serveJob) { Stop-Job $serveJob -EA SilentlyContinue | Out-Null; Remove-Job $serveJob -Force -EA SilentlyContinue | Out-Null }
}
