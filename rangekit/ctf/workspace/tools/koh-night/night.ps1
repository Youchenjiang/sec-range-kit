# night.ps1 - the one command to start at the beginning of the contest. ASCII ONLY.
#
#   .\tools\koh-night\night.ps1 -Config tools/koh-night/config.json
#
# Run it from the workspace root in a terminal that stays open. Ctrl+C stops it.
# It first checks everything the night needs and rings if something is missing. Nothing makes a sound inside
# the "night" hours of the config. Then it checks for rule
# changes for ever; on a change it starts auto_night.py (AI rewrite, gate, upload). The PC is kept awake.
param(
    [Parameter(Mandatory = $true)][string]$Config,
    [int]$Seconds = 120,
    [int]$Ticks = 0,          # 0 = forever; a number is for tests
    [switch]$SkipCheck,       # for tests
    [switch]$Quiet            # no sound, for tests
)
$dir = 'tools/koh-night'
if ($Config -match '[^A-Za-z0-9_./-]') { throw 'use a plain relative path with forward slashes for -Config' }
if (-not (Test-Path -LiteralPath $Config)) { throw "no such config: $Config" }
$cfg = Get-Content -LiteralPath $Config -Raw -Encoding UTF8 | ConvertFrom-Json
$sub = 'state'; if ($cfg.state_dir) { $sub = $cfg.state_dir }
$state = Join-Path (Split-Path -Parent (Resolve-Path -LiteralPath $Config).Path) $sub
$flag = Join-Path $state 'ring.flag'

function Invoke-Siren { if ($Quiet) { Write-Output 'RING'; return }; 1..6 | ForEach-Object { [Console]::Beep(1800, 350); [Console]::Beep(900, 350) } }

function Test-Night {
    $n = $cfg.night
    if (-not $n) { return $false }
    $t = Get-Date -Format 'HH\:mm'
    if ($n.from -lt $n.to) { return ($t -ge $n.from -and $t -lt $n.to) }
    return ($t -ge $n.from -or $t -lt $n.to)
}

# kali.ps1 throws when WSL is missing or does not answer: that is a failed check, not the end of the watch.
function Invoke-Kali([string]$Line) {
    try { & .\kali.ps1 $Line } catch { Write-Output "$_"; $global:LASTEXITCODE = 1 }
}

Add-Type -Namespace KohNight -Name Power -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint f);'
[void][KohNight.Power]::SetThreadExecutionState([uint32]2147483649)   # stay awake, screen may turn off

if (-not $SkipCheck) {
    Invoke-Kali "python3 -I $dir/koh_night.py -c $Config check"
    if ($LASTEXITCODE -ne 0) { Write-Output 'Fix the BAD lines above and start again. Watching meanwhile.'; if (-not (Test-Night)) { Invoke-Siren } }
}
$fails = 0; $n = 0; $worker = $null; $told = $false
try {
    while ($true) {
        $out = Invoke-Kali "python3 -I $dir/koh_night.py -c $Config tick"
        if ($LASTEXITCODE -eq 0) { $fails = 0; $told = $false } else { $fails++; Write-Output "$(Get-Date -Format 'HH:mm:ss') check failed ($fails)" }
        $out | ForEach-Object { Write-Output $_ }
        # once per breakdown; one that starts at night sounds in the morning if it is still there
        if ($fails -ge 3 -and -not $told -and -not (Test-Night)) { Invoke-Siren; $told = $true }
        if (Test-Path -LiteralPath $flag) { Remove-Item -LiteralPath $flag -Confirm:$false; Invoke-Siren }
        if (@($out | Where-Object { $_ -like 'QUEUE *' }).Count -and ($null -eq $worker -or $worker.HasExited)) {
            $log = Join-Path $state ('worker-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.log.txt')
            $worker = Start-Process powershell.exe -PassThru -WindowStyle Hidden -RedirectStandardOutput $log -ArgumentList `
                "-NoProfile -ExecutionPolicy Bypass -File .\kali.ps1 `"python3 -I $dir/auto_night.py -c $Config`""
            Write-Output "$(Get-Date -Format 'HH:mm:ss') AI job started, log $log"
        }
        $n++; if ($Ticks -and $n -ge $Ticks) { break }
        Start-Sleep -Seconds $Seconds
    }
} finally {
    [void][KohNight.Power]::SetThreadExecutionState([uint32]2147483648)
}
if ($worker) { $worker.WaitForExit() }   # only reached with -Ticks
