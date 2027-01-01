# hunt_ioc.ps1 - READ-ONLY search for indicators of compromise. Deletes, stops and changes nothing;
# the only file it writes is the -Out CSV.
#
#   .\hunt_ioc.ps1 -Ioc iocs.csv -Path C:\Users                        # files and download marks (Zone.Identifier)
#   .\hunt_ioc.ps1 -Ioc iocs.csv -Path C:\Users -System -Out hits.csv  # also DNS cache, connections, autoruns,
#                                                                      # event logs (run as administrator)
#
# -Ioc is a CSV with the columns type,value,note. type: sha256, ip, regex, or anything else (domain, url,
# email, ...) for a literal match. Literal values may be defanged (hxxp, [.]). Matching ignores case.
# Run it only on machines you are allowed to examine. A hit is a lead, not proof. ASCII ONLY.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string[]]$Path,
    [Parameter(Mandatory = $true)][string]$Ioc,
    [switch]$System,
    [string]$Out,
    [int]$MaxMB = 20,
    [int]$Days = 60
)
$ErrorActionPreference = 'Continue'
$hash = @{}
$rules = @(foreach ($i in (Import-Csv -LiteralPath $Ioc -ErrorAction Stop)) {
    $value = ([string]$i.value).Trim()
    if (-not $value) { continue }   # an empty pattern would match everything
    if ($i.type -eq 'sha256') { $hash[$value] = $i; continue }
    if ($i.type -ne 'regex') { $value = $value.Replace('hxxp', 'http').Replace('[.]', '.') }
    $pattern = switch ($i.type) {
        'regex' { $value }
        'ip' { '(?<![\d.])' + [regex]::Escape($value) + '(?![\d.])' }
        default { [regex]::Escape($value) }
    }
    [pscustomobject]@{ Ioc = $i; Rx = New-Object regex($pattern, 'IgnoreCase,Compiled') }
})
if (-not $rules.Count -and -not $hash.Count) { throw "no indicators loaded from $Ioc" }
$any = $null
if ($rules.Count) {
    $any = New-Object regex((($rules | ForEach-Object { '(?:' + $_.Rx.ToString() + ')' }) -join '|'), 'IgnoreCase,Compiled')
}
$hits = New-Object System.Collections.Generic.List[object]
function Add-Hit($Source, $Where, $Type, $Value, $Note) {
    $hits.Add([pscustomobject]@{ source = $Source; where = $Where; type = $Type; value = $Value; note = $Note })
}
function Test-Text($Source, $Where, [string]$Text) {
    if (-not $any -or -not $any.IsMatch($Text)) { return }
    foreach ($r in $rules) {
        if ($r.Rx.IsMatch($Text)) { Add-Hit $Source $Where $r.Ioc.type $r.Ioc.value $r.Ioc.note }
    }
}

$latin = [Text.Encoding]::GetEncoding(28591)
$sha = [Security.Cryptography.SHA256]::Create()
$count = 0
$skipped = 0
# the indicator list and an earlier result would match themselves
$self = @((Resolve-Path -LiteralPath $Ioc).Path, $PSCommandPath)
if ($Out -and (Test-Path -LiteralPath $Out)) { $self += (Resolve-Path -LiteralPath $Out).Path }
foreach ($f in (Get-ChildItem -LiteralPath $Path -Recurse -File -Force -ErrorAction SilentlyContinue)) {
    if ($self -contains $f.FullName) { continue }
    # download mark first: it survives renaming and works for files of any size
    try {
        $mark = (Get-Content -LiteralPath $f.FullName -Stream Zone.Identifier -ErrorAction Stop) -join "`n"
        Test-Text 'download-mark' $f.FullName $mark
    } catch { Write-Verbose "no download mark: $($f.FullName)" }
    if ($f.Length -gt $MaxMB * 1MB) { $skipped++; continue }
    try {
        # share ReadWrite so that open browser databases can be read
        $stream = [IO.File]::Open($f.FullName, 'Open', 'Read', 'ReadWrite,Delete')
        try {
            $memory = New-Object IO.MemoryStream
            $stream.CopyTo($memory)
            $bytes = $memory.ToArray()
        } finally { $stream.Dispose() }
    } catch { $skipped++; continue }
    $count++
    $digest = [BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-', '')
    if ($hash.ContainsKey($digest)) { Add-Hit 'file-hash' $f.FullName 'sha256' $digest $hash[$digest].note }
    $text = $latin.GetString($bytes)
    Test-Text 'file-content' $f.FullName $text
    if ($text.IndexOf([char]0) -ge 0) { Test-Text 'file-content-utf16' $f.FullName ($text.Replace([string][char]0, '')) }
}

if ($System) {
    foreach ($x in (Get-DnsClientCache -ErrorAction SilentlyContinue)) { Test-Text 'dns-cache' $x.Entry ($x.Entry + ' ' + $x.Data) }
    foreach ($x in (Get-NetTCPConnection -ErrorAction SilentlyContinue)) {
        Test-Text 'connection' ('pid ' + $x.OwningProcess) ([string]$x.RemoteAddress)
    }
    # review:* rows are leads without an indicator match: programs that start on their own from user-writable folders
    $odd = '\\(AppData|Temp|ProgramData|Users\\Public|Downloads)\\'
    foreach ($x in (Get-CimInstance Win32_StartupCommand -ErrorAction SilentlyContinue)) {
        Test-Text 'autorun' $x.Name $x.Command
        if ($x.Command -match $odd) { Add-Hit 'review:autorun' $x.Name 'path' $x.Command $x.Location }
    }
    foreach ($x in (Get-CimInstance Win32_Service -ErrorAction SilentlyContinue)) {
        Test-Text 'service' $x.Name $x.PathName
        if ($x.PathName -match $odd) { Add-Hit 'review:service' $x.Name 'path' $x.PathName $x.StartName }
    }
    foreach ($x in (Get-ScheduledTask -ErrorAction SilentlyContinue)) {
        $command = ($x.Actions | ForEach-Object { [string]$_.Execute + ' ' + [string]$_.Arguments }) -join ' ; '
        Test-Text 'task' $x.TaskName $command
        if ($command -match $odd) { Add-Hit 'review:task' ($x.TaskPath + $x.TaskName) 'command' $command '' }
    }
    # lateral movement leads: new service, new task, explicit credentials, log cleared
    $since = (Get-Date).AddDays(-$Days)
    foreach ($q in @{ LogName = 'System'; Id = 7045 }, @{ LogName = 'Security'; Id = 4697, 4698, 4648, 1102 }) {
        $q.StartTime = $since
        try {
            foreach ($e in (Get-WinEvent -FilterHashtable $q -MaxEvents 500 -ErrorAction Stop)) {
                $lines = $e.Message -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 8
                Add-Hit 'review:event' $e.TimeCreated.ToString('s') ([string]$e.Id) ($lines -join ' | ') ''
            }
        } catch { Write-Warning ($q.LogName + ' log: ' + $_.Exception.Message) }
    }
}
Write-Host ("files read: $count  skipped (too big or locked): $skipped  hits: " + $hits.Count)
if ($Out) { $hits | Export-Csv -LiteralPath $Out -NoTypeInformation -Encoding UTF8 }
$hits
