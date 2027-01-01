# open_link.ps1 - run INSIDE the VM (elevated): opens ONE link of a defanged link list in a private Firefox
# window, with a new profile, the proxy set, downloads and prompts restricted, and HAR and HTTP logs kept.
#
#   .\open_link.ps1 -Id 03 -Links C:\linklab\links.txt -ProxyHost <host-only IP>
#
# -Links holds "NN hxxp://..." lines (python -m rangekit.dfir.eml links). -Id dry is a dry run on example.com,
# which the proxy refuses unless you allow it. Firefox runs without admin rights. Evidence: <OutDir>\ev<Id>,
# then ev<Id>_2 and so on: every run gets its own folder and browser profile.
# -PrepareOnly writes the profile and start page and opens nothing. ASCII ONLY.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][ValidatePattern('^(\d\d+|dry)$')][string]$Id,
    [Parameter(Mandatory = $true)][string]$Links,
    [Parameter(Mandatory = $true)][ValidatePattern('^[\w.-]+$')][string]$ProxyHost,
    [int]$ProxyPort = 8888,
    [string]$OutDir = 'C:\linklab',
    [int]$DelaySeconds = 12,
    [switch]$PrepareOnly
)
$ErrorActionPreference = 'Stop'
if (-not $PrepareOnly -and (Get-CimInstance Win32_ComputerSystem).Model -notmatch 'Virtual|VMware') {
    throw 'do not run this on the host'
}
$line = @(@('dry hxxp://example[.]com/dryrun') + @(Get-Content -LiteralPath $Links) | Where-Object { $_ -like "$Id *" })
if ($line.Count -ne 1) { throw "link $Id not found exactly once" }
$url = $line[0].Substring($Id.Length + 1).Trim().Replace('hxxp', 'http').Replace('[.]', '.')
if ($url -notmatch '^https?://\S+$') { throw "link $Id is not an http link" }
$base = [IO.Path]::GetFullPath((Join-Path $OutDir "ev$Id"))
$ev = $base
for ($n = 2; Test-Path -LiteralPath $ev; $n++) { $ev = "${base}_$n" }
# these characters would change the meaning of the batch file below
if ($ev -match '["%&^<>|]') { throw "unsupported character in $ev" }
$prof = "$ev\profile"
New-Item -ItemType Directory -Force $OutDir | Out-Null
# without -Force this fails if another run took the folder in the meantime
New-Item -ItemType Directory $ev | Out-Null
New-Item -ItemType Directory $prof, "$ev\har" | Out-Null
$har = "$ev\har".Replace('\', '\\')
@"
user_pref("network.proxy.type", 1);
user_pref("network.proxy.http", "$ProxyHost");
user_pref("network.proxy.http_port", $ProxyPort);
user_pref("network.proxy.ssl", "$ProxyHost");
user_pref("network.proxy.ssl_port", $ProxyPort);
user_pref("network.proxy.no_proxies_on", "");
user_pref("network.trr.mode", 5);
user_pref("network.http.http3.enable", false);
user_pref("media.peerconnection.enabled", false);
user_pref("network.captive-portal-service.enabled", false);
user_pref("network.connectivity-service.enabled", false);
user_pref("network.protocol-handler.external-default", false);
user_pref("browser.safebrowsing.malware.enabled", false);
user_pref("browser.safebrowsing.phishing.enabled", false);
user_pref("browser.safebrowsing.downloads.enabled", false);
user_pref("browser.download.useDownloadDir", false);
user_pref("browser.download.always_ask_before_handling_new_types", true);
user_pref("permissions.default.desktop-notification", 2);
user_pref("permissions.default.geo", 2);
user_pref("permissions.default.camera", 2);
user_pref("permissions.default.microphone", 2);
user_pref("xpinstall.enabled", false);
user_pref("media.gmp-provider.enabled", false);
user_pref("media.gmp-manager.updateEnabled", false);
user_pref("media.gmp-widevinecdm.enabled", false);
user_pref("signon.rememberSignons", false);
user_pref("app.update.auto", false);
user_pref("app.normandy.enabled", false);
user_pref("datareporting.policy.dataSubmissionEnabled", false);
user_pref("datareporting.healthreport.uploadEnabled", false);
user_pref("toolkit.telemetry.enabled", false);
user_pref("browser.shell.checkDefaultBrowser", false);
user_pref("browser.aboutwelcome.enabled", false);
user_pref("browser.startup.homepage_override.mstone", "ignore");
user_pref("termsofuse.bypassNotification", true);
user_pref("devtools.toolbox.selectedTool", "netmonitor");
user_pref("devtools.netmonitor.persistlog", true);
user_pref("devtools.netmonitor.har.enableAutoExportToFile", true);
user_pref("devtools.netmonitor.har.includeResponseBodies", true);
user_pref("devtools.netmonitor.har.defaultLogDir", "$har");
"@ | Out-File "$prof\user.js" -Encoding ascii
# local start page: the developer tools are open before the link is loaded, so the first request is recorded too.
# "<" is escaped so that a link cannot close the script element.
$target = (ConvertTo-Json $url).Replace('<', '\u003c')
"<!doctype html><title>start $Id</title>opening link $Id in $DelaySeconds s<script>setTimeout(function(){location.replace($target)},$($DelaySeconds * 1000))</script>" |
    Out-File "$ev\go.html" -Encoding ascii
# full request and response headers, also when the HAR export fails
$page = ([Uri]"$ev\go.html").AbsoluteUri.Replace('%', '%%')
@"
@echo off
set MOZ_LOG=timestamp,nsHttp:3
set MOZ_LOG_FILE=$ev\http
start "" "%ProgramFiles%\Mozilla Firefox\firefox.exe" -no-remote -profile "$prof" -devtools -private-window "$page"
"@ | Out-File "$ev\run.cmd" -Encoding ascii
if ($PrepareOnly) { "prepared $ev"; return }
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$task = 'linklab-' + (Split-Path $ev -Leaf)
$action = New-ScheduledTaskAction -Execute "$ev\run.cmd"
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
Register-ScheduledTask -TaskName $task -Action $action -Principal $principal -Force | Out-Null
"$(Get-Date -Format o) opening link $Id" | Out-File "$ev\opened.txt" -Encoding ascii
Start-ScheduledTask -TaskName $task
"opened link $Id, evidence in $ev"
