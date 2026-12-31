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

    This helper walks the tree over the \\?\ prefix (which honours long paths
    regardless of registry settings) and deletes what it listed.

    A junction or symbolic link is removed as a link and NEVER followed: what it
    points to is outside the tree and stays. When any folder cannot be listed,
    nothing at all is deleted.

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

function Get-LongPath([string] $Dir) {
    if ($Dir.StartsWith('\\?\')) { return $Dir }
    if ($Dir.StartsWith('\\')) { return '\\?\UNC\' + $Dir.Substring(2) }
    return '\\?\' + $Dir
}

function Test-Link($Entry) {
    return [bool]($Entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint)
}

# Everything under $Top without following a link. Throws when a folder cannot be listed.
# Folders come out parents first, so deleting them in reverse order meets no child.
function Get-Tree([System.IO.DirectoryInfo] $Top) {
    $files = New-Object System.Collections.Generic.List[System.IO.FileSystemInfo]
    $folders = New-Object System.Collections.Generic.List[System.IO.FileSystemInfo]
    $queue = New-Object System.Collections.Generic.Queue[System.IO.DirectoryInfo]
    $queue.Enqueue($Top)
    while ($queue.Count) {
        $folder = $queue.Dequeue()
        $folders.Add($folder)
        if (Test-Link $folder) { continue }
        foreach ($entry in $folder.GetFileSystemInfos()) {
            if ($entry -is [System.IO.DirectoryInfo]) { $queue.Enqueue($entry) } else { $files.Add($entry) }
        }
    }
    return [pscustomobject]@{ Files = $files; Folders = $folders }
}

function Remove-Entry($Entry) {
    if (-not (Test-Link $Entry)) {
        $Entry.Attributes = $Entry.Attributes -band (-bnot [System.IO.FileAttributes]::ReadOnly)
    }
    $Entry.Delete()  # on a folder this is not recursive: a junction goes, its target stays
}

if (-not (Test-Path -LiteralPath $Path)) {
    Write-Output "Not found: $Path"
    return
}

$full = (Resolve-Path -LiteralPath $Path).ProviderPath
Write-Output "Target : $full"
try {
    $tree = Get-Tree (New-Object System.IO.DirectoryInfo (Get-LongPath $full))
} catch {
    Write-Output "CANNOT LIST the whole tree, nothing deleted: $($_.Exception.Message)"
    exit 1
}
$safe = $tree.Files.Count
# Only for the warning below; a link at the top would make this count files outside the tree.
$naive = 0
if (-not (Test-Link (Get-Item -LiteralPath $full -Force))) {
    $naive = @(Get-ChildItem -LiteralPath $full -Recurse -File -Force -ErrorAction SilentlyContinue).Count
}
Write-Output "Files  : naive Get-ChildItem = $naive   |   long-path-safe = $safe"
if ($naive -lt $safe) {
    Write-Output "  !! MISMATCH: the naive count is UNDER-reporting >260-char paths. Trust the safe count."
}

if (-not $Execute) {
    Write-Output "DRY RUN (no -Execute). Nothing deleted."
    return
}

$entries = @($tree.Files)
for ($i = $tree.Folders.Count - 1; $i -ge 0; $i--) { $entries += $tree.Folders[$i] }
foreach ($entry in $entries) {
    try { Remove-Entry $entry } catch { Write-Output "  cannot delete $($entry.FullName): $($_.Exception.Message)" }
}

if (Test-Path -LiteralPath $full) {
    Write-Output "STILL EXISTS: $full"
    exit 1
}
Write-Output "REMOVED + verified gone: $full"
