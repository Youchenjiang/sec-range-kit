<#
.SYNOPSIS
    Long-path-safe recursive delete + verification for Windows, for the
    "reclaim local space" step of the post-contest cleanup SOP.

.DESCRIPTION
    Windows gotcha this exists to defeat: Get-ChildItem -Recurse (and therefore a
    plain `Remove-Item -Recurse`) SILENTLY SKIPS paths longer than MAX_PATH (260
    chars) unless long-path support is active for the call. The failure is quiet
    on BOTH ends: the delete leaves deep sub-trees behind AND a follow-up
    `Get-ChildItem -Recurse | Measure` under-counts them, so you get a false
    "all clear". Forensic evidence trees (Safari/Chrome cache dirs, Unity
    PackageCache, nested CTF corpora) routinely blow past 260 chars.

    This helper deletes with the robocopy mirror-empty trick + a \\?\ long-path
    Remove-Item, then VERIFIES emptiness via [IO.Directory]::EnumerateFiles over
    the \\?\ prefix (which honours long paths regardless of registry settings).

.PARAMETER Path
    Directory tree to remove.

.PARAMETER Execute
    Actually delete. Without it the script is a DRY RUN: it only reports the
    long-path-safe file count so you can see what a naive count would miss.

.EXAMPLE
    # See the true file count (naive Get-ChildItem may report fewer):
    .\win-safe-rmtree.ps1 -Path 'D:\LabData\CyberDefender'

.EXAMPLE
    # Delete it for real, then confirm the tree is gone:
    .\win-safe-rmtree.ps1 -Path 'D:\LabData\CyberDefender' -Execute

.NOTES
    Preserve -> verify on origin -> only then reclaim. This script is the
    "reclaim" tool; it does not preserve anything. Run it only after the keep-set
    is committed/archived and verified.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string] $Path,
    [switch] $Execute
)

function Get-TreeFileCount {
    # Long-path-safe recursive file count. \\?\ makes EnumerateFiles honour
    # >260-char paths even when Get-ChildItem would quietly skip them.
    param([string] $Dir)
    $lp = '\\?\' + (Resolve-Path -LiteralPath $Dir).Path
    try {
        return @([System.IO.Directory]::EnumerateFiles($lp, '*', [System.IO.SearchOption]::AllDirectories)).Count
    } catch {
        return "ERR: $($_.Exception.Message)"
    }
}

if (-not (Test-Path -LiteralPath $Path)) {
    Write-Output "Not found: $Path"
    return
}

$full  = (Resolve-Path -LiteralPath $Path).Path
$naive = @(Get-ChildItem -LiteralPath $full -Recurse -File -Force -ErrorAction SilentlyContinue).Count
$safe  = Get-TreeFileCount -Dir $full

Write-Output "Target : $full"
Write-Output "Files  : naive Get-ChildItem = $naive   |   long-path-safe = $safe"
if ($naive -ne $safe) {
    Write-Output "  !! MISMATCH: the naive count is UNDER-reporting >260-char paths. Trust the safe count."
}

if (-not $Execute) {
    Write-Output "DRY RUN (no -Execute). Nothing deleted."
    return
}

# Delete via robocopy mirror-empty (handles long paths), then \\?\ Remove-Item.
$empty = Join-Path $env:TEMP ('empty_' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $empty -Force | Out-Null
try {
    robocopy $empty $full /MIR /NFL /NDL /NJH /NJS /NP /R:1 /W:1 | Out-Null  # robocopy exit 1-7 are success codes
    Remove-Item -LiteralPath $full -Recurse -Force -ErrorAction SilentlyContinue
} finally {
    Remove-Item -LiteralPath $empty -Recurse -Force -ErrorAction SilentlyContinue
}

if (Test-Path -LiteralPath $full) {
    $left = Get-TreeFileCount -Dir $full
    Write-Output "STILL EXISTS: $full (long-path-safe files left = $left)"
} else {
    Write-Output "REMOVED + verified gone: $full"
}
