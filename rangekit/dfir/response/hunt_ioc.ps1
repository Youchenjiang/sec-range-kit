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
$limit = [TimeSpan]::FromSeconds(5)   # a pathological regex must not stall the whole search
$failures = New-Object System.Collections.Generic.List[string]
$rules = @(foreach ($i in (Import-Csv -LiteralPath $Ioc -ErrorAction Stop)) {
    $value = ([string]$i.value).Trim()
    if (-not $value) { continue }   # an empty pattern would match everything
    if ($i.type -eq 'sha256') { $hash[$value] = $i; continue }
    if ($i.type -ne 'regex') { $value = $value -replace 'hxxp', 'http' -replace '\[\.\]', '.' }
    $pattern = switch ($i.type) {
        'regex' { $value }
        'ip' { '(?<![\d.])' + [regex]::Escape($value) + '(?![\d.])' }
        default { [regex]::Escape($value) }
    }
    [pscustomobject]@{ Ioc = $i; Rx = New-Object regex($pattern, 'IgnoreCase,Compiled', $limit) }
})
if (-not $rules.Count -and -not $hash.Count) { throw "no indicators loaded from $Ioc" }
$hits = New-Object System.Collections.Generic.List[object]
function Add-Hit($Source, $Where, $Type, $Value, $Note) {
    $hits.Add([pscustomobject]@{ source = $Source; where = $Where; type = $Type; value = $Value; note = $Note })
}
# returns $true when an indicator matched
function Test-Text($Source, $Where, [string]$Text) {
    $found = $false
    foreach ($r in $rules) {
        try {
            if ($r.Rx.IsMatch($Text)) { Add-Hit $Source $Where $r.Ioc.type $r.Ioc.value $r.Ioc.note; $found = $true }
        } catch { $failures.Add("regex $($r.Ioc.value) timed out on $Where") }
    }
    $found
}

$latin = [Text.Encoding]::GetEncoding(28591)
$sha = [Security.Cryptography.SHA256]::Create()
$count = 0
$skipped = 0
# the indicator list and an earlier result would match themselves
$self = @((Resolve-Path -LiteralPath $Ioc).Path, $PSCommandPath)
if ($Out -and (Test-Path -LiteralPath $Out)) { $self += (Resolve-Path -LiteralPath $Out).Path }
$seen = New-Object 'System.Collections.Generic.HashSet[string]' ([StringComparer]::OrdinalIgnoreCase)
$walk = @()
$files = Get-ChildItem -LiteralPath $Path -Recurse -File -Force -ErrorAction SilentlyContinue -ErrorVariable walk
foreach ($f in $files) {
    # overlapping -Path roots must not report a file twice
    if (($self -contains $f.FullName) -or -not $seen.Add($f.FullName)) { continue }
    # download mark first: it survives renaming and works for files of any size
    try {
        $mark = (Get-Content -LiteralPath $f.FullName -Stream Zone.Identifier -ErrorAction Stop) -join "`n"
        $null = Test-Text 'download-mark' $f.FullName $mark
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
    $null = Test-Text 'file-content' $f.FullName $text
    if ($text.IndexOf([char]0) -ge 0) {
        $null = Test-Text 'file-content-utf16' $f.FullName ($text.Replace([string][char]0, ''))
    }
}
foreach ($e in $walk) { $failures.Add("not listed: $($e.TargetObject)") }

if ($System) {
    $quiet = @{ ErrorAction = 'SilentlyContinue'; ErrorVariable = 'problem' }
    function Read-Live($Name, [scriptblock]$Query) {
        $problem = $null
        . $Query   # dot-sourced, so that -ErrorVariable is set in this scope
        if ($problem) { $failures.Add("${Name}: $($problem[0].Exception.Message)") }
    }
    foreach ($x in (Read-Live 'dns cache' { Get-DnsClientCache @quiet })) {
        $null = Test-Text 'dns-cache' $x.Entry ($x.Entry + ' ' + $x.Data)
    }
    foreach ($x in (Read-Live 'connections' { Get-NetTCPConnection @quiet })) {
        $null = Test-Text 'connection' ('pid ' + $x.OwningProcess) ([string]$x.RemoteAddress)
    }
    # review:* rows are leads that matched no indicator: programs that start on their own from user-writable folders
    $odd = '\\(AppData|Temp|ProgramData|Users\\Public|Downloads)\\'
    foreach ($x in (Read-Live 'autoruns' { Get-CimInstance Win32_StartupCommand @quiet })) {
        if (-not (Test-Text 'autorun' $x.Name $x.Command) -and $x.Command -match $odd) {
            Add-Hit 'review:autorun' $x.Name 'path' $x.Command $x.Location
        }
    }
    foreach ($x in (Read-Live 'services' { Get-CimInstance Win32_Service @quiet })) {
        if (-not (Test-Text 'service' $x.Name $x.PathName) -and $x.PathName -match $odd) {
            Add-Hit 'review:service' $x.Name 'path' $x.PathName $x.StartName
        }
    }
    foreach ($x in (Read-Live 'scheduled tasks' { Get-ScheduledTask @quiet })) {
        $command = ($x.Actions | ForEach-Object { [string]$_.Execute + ' ' + [string]$_.Arguments }) -join ' ; '
        if (-not (Test-Text 'task' $x.TaskName $command) -and $command -match $odd) {
            Add-Hit 'review:task' ($x.TaskPath + $x.TaskName) 'command' $command ''
        }
    }
    # lateral movement leads: new service, new task, explicit credentials, log cleared
    $since = (Get-Date).AddDays(-$Days)
    foreach ($q in @{ LogName = 'System'; Id = 7045 }, @{ LogName = 'Security'; Id = 4697, 4698, 4648, 1102 }) {
        $q.StartTime = $since
        try {
            foreach ($e in (Get-WinEvent -FilterHashtable $q -MaxEvents 500 -ErrorAction Stop)) {
                $when = $e.TimeCreated.ToString('s')
                if (Test-Text 'event' "$when id $($e.Id)" $e.Message) { continue }
                $lines = $e.Message -split "`r?`n" | Where-Object { $_.Trim() } | Select-Object -First 8
                Add-Hit 'review:event' $when ([string]$e.Id) ($lines -join ' | ') ''
            }
        } catch {
            # "no events" is a normal answer; anything else means the log was not searched
            if ($_.FullyQualifiedErrorId -notlike 'NoMatchingEventsFound*') {
                $failures.Add("$($q.LogName) log: $($_.Exception.Message)")
            }
        }
    }
    $me = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        $failures.Add('not elevated: the Security log and other users'' items may be missing')
    }
}
Write-Host ("files read: $count  skipped (too big or locked): $skipped  hits: " + $hits.Count)
if ($failures.Count) {
    Write-Warning "INCOMPLETE SEARCH: $($failures.Count) problem(s); no hit does not mean clean"
    $failures | Select-Object -First 20 | ForEach-Object { Write-Warning $_ }
}
if ($Out) {
    # text from the examined machine must not become a spreadsheet formula
    $hits | ForEach-Object {
        $row = [ordered]@{}
        foreach ($p in $_.PSObject.Properties) { $row[$p.Name] = ([string]$p.Value) -replace '^(?=[=+\-@\t\r])', "'" }
        [pscustomobject]$row
    } | Export-Csv -LiteralPath $Out -NoTypeInformation -Encoding UTF8
}
$hits
