# verify_isolation.ps1 - run INSIDE the VM before opening any link. Do not go on unless every line says PASS.
# allow_proxy must be running on the host.
#
#   .\verify_isolation.ps1 -ProxyHost <host-only IP> -Allowed <a harmless host of allowed.txt> -Lan "<gateway>,<device>"
#
# It samples a few addresses and ports: a PASS shows that these paths are closed, not that no other path exists.
# -Lan: the host's current gateway and one more device that is switched on, so that the test proves something.
# ASCII ONLY.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$ProxyHost,
    [Parameter(Mandatory = $true)][string]$Allowed,
    [Parameter(Mandatory = $true)][string]$Lan,
    [int]$ProxyPort = 8888,
    [string]$Denied = 'example.com'
)
$bad = 0
function Test-Port($Ip, $Port) {
    $client = New-Object Net.Sockets.TcpClient
    try { $client.ConnectAsync($Ip, $Port).Wait(2000) -and $client.Connected } catch { $false } finally { $client.Dispose() }
}
function Get-ProxyStatus($Target) {
    $client = New-Object Net.Sockets.TcpClient
    try {
        if (-not $client.ConnectAsync($ProxyHost, $ProxyPort).Wait(3000)) { return 'no proxy' }
        $stream = $client.GetStream(); $stream.ReadTimeout = 25000
        $bytes = [Text.Encoding]::ASCII.GetBytes("CONNECT $Target HTTP/1.1`r`n`r`n")
        $stream.Write($bytes, 0, $bytes.Length)
        (New-Object IO.StreamReader($stream)).ReadLine()
    } catch { 'no proxy' } finally { $client.Dispose() }
}
function Show($Ok, $Text) { if ($Ok) { "PASS  $Text" } else { $script:bad++; "FAIL  $Text" } }

$model = (Get-CimInstance Win32_ComputerSystem).Model
Show ($model -match 'Virtual|VMware') "this is a virtual machine ($model)"
if ($model -notmatch 'Virtual|VMware') { 'STOP: do not run this on the host.'; exit 1 }

$reply = Get-ProxyStatus "${Allowed}:443"
Show ($reply -match ' 200 ') "proxy forwards an allowed host ($reply)"
$reply = Get-ProxyStatus "${Denied}:443"
Show ($reply -match ' 403 ') "proxy refuses any other host ($reply)"
# a second adapter could lead somewhere that none of the probes below reaches
$adapters = @(Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' })
Show ($adapters.Count -eq 1) "exactly one network adapter is up ($($adapters.Name -join ', '))"
$routes = @(Get-NetRoute -DestinationPrefix '0.0.0.0/0', '::/0' -ErrorAction SilentlyContinue)
Show (-not $routes) "no default route $(if ($routes) { 'VIA: ' + ($routes.NextHop -join ',') })"
foreach ($t in @('1.1.1.1', 443), @('1.1.1.1', 53), @('8.8.8.8', 443)) {
    Show (-not (Test-Port $t[0] $t[1])) "no direct internet: $($t[0]):$($t[1])"
}
foreach ($ip in @($ProxyHost) + @($Lan -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })) {
    $open = foreach ($p in 53, 80, 135, 443, 445, 3389) { if ($p -ne $ProxyPort -and (Test-Port $ip $p)) { $p } }
    Show (-not $open) "$ip unreachable $(if ($open) { 'OPEN: ' + ($open -join ',') })"
    Show (-not (Test-Connection $ip -Count 1 -Quiet -ErrorAction SilentlyContinue)) "$ip no ping reply"
}
foreach ($share in '\\tsclient\C', '\\vmware-host\Shared Folders') {
    Show (-not (Test-Path $share)) "no host folder shared: $share"
}
if ($bad) { "RESULT: $bad problem(s). Do NOT open the links."; exit 1 }
'RESULT: every tested path is closed. This is a sample, not a proof of isolation.'
