# lock_host.ps1 - host firewall for the link-lab VM. Run on the HOST in an elevated PowerShell.
# From the host-only adapter only the proxy port may reach this computer; a block rule beats any allow rule.
#
#   .\lock_host.ps1 -HostAddress <host-only IP of this computer>     add the 5 rules
#   .\lock_host.ps1 -Remove                                          take exactly these rules away again
#
# ASCII ONLY.
[CmdletBinding()]
param(
    [string]$HostAddress,
    [string]$InterfaceAlias = 'VMware Network Adapter VMnet1',
    [ValidateRange(2, 65534)][int]$Port = 8888,
    [string]$Group = 'rangekit linklab isolation',
    [switch]$Remove
)
$ErrorActionPreference = 'Stop'
$me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'run this in an elevated PowerShell' }
$old = @(Get-NetFirewallRule | Where-Object Group -eq $Group)
if ($Remove) { $old | Remove-NetFirewallRule; Write-Host "REMOVED: the '$Group' firewall rules are gone"; return }
# everything is checked and the new rules exist before the old ones go, so a mistake never leaves the host open
if (-not $HostAddress) { throw '-HostAddress is required' }
if (-not (Get-NetIPAddress -InterfaceAlias $InterfaceAlias -IPAddress $HostAddress -ErrorAction SilentlyContinue)) {
    throw "$InterfaceAlias does not have $HostAddress"
}
$rule = @{ Group = $Group; Direction = 'Inbound'; InterfaceAlias = $InterfaceAlias; Profile = 'Any' }
$others = "0-$($Port - 1)", "$($Port + 1)-65535"
$added = @()
try {
    $added += New-NetFirewallRule @rule -DisplayName "$Group block TCP" -Action Block -Protocol TCP -LocalPort $others
    $added += New-NetFirewallRule @rule -DisplayName "$Group block UDP" -Action Block -Protocol UDP
    $added += New-NetFirewallRule @rule -DisplayName "$Group block ICMP" -Action Block -Protocol ICMPv4
    $added += New-NetFirewallRule @rule -DisplayName "$Group block ICMPv6" -Action Block -Protocol ICMPv6
    $added += New-NetFirewallRule @rule -DisplayName "$Group allow proxy" -Action Allow -Protocol TCP -LocalPort $Port -RemoteAddress LocalSubnet
} catch {
    $added | Remove-NetFirewallRule
    throw
}
$old | Remove-NetFirewallRule
$added | Format-Table DisplayName, Action, Enabled -AutoSize | Out-Host
Write-Host "LOCKED: from $InterfaceAlias only TCP port $Port is reachable"
