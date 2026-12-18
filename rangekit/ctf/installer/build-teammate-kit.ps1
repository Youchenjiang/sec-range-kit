# build-teammate-kit.ps1 - build the teammate CTF kit zip from this repository.
#
#   .\build-teammate-kit.ps1                              # generic kit -> <repo>\dist\ctf-teammate-kit.zip
#   .\build-teammate-kit.ps1 -EventDir D:\ctf\myevent     # inject a filled-in event (kept outside the repo)
#   .\build-teammate-kit.ps1 -ScanOnly                    # stage + scan, no zip
#
# One command: stages the installer, the workspace source and the kit's own skills,
# scans the result for secrets and personal paths, then writes a reproducible zip
# (fixed timestamps, sorted entries, LF/CRLF normalised) with SHA256.txt.
#
# -EventDir may hold any of: EVENT-INFO.md, TEAM-RULES.md (go into the workspace docs\),
# manual.zh-TW.md (goes next to README.md in the zip), forbidden.txt (one extra string per
# line that must never appear in the kit, for example a VPN peer name). The folder must be
# OUTSIDE the repository: event data never gets committed.
#
# ASCII ONLY.

[CmdletBinding()]
param(
    [string]$OutDir = '',
    [string]$EventDir = '',
    [string[]]$ForbiddenText = @(),
    [switch]$ScanOnly
)

$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$root = (Resolve-Path (Join-Path $here '..\..\..')).Path
if (-not $OutDir) { $OutDir = Join-Path $root 'dist' }
$stamp = [DateTimeOffset]::new(2026, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
$utf8 = New-Object System.Text.UTF8Encoding($false)

function Fail($m) { Write-Host ('BUILD FAILED: ' + $m) -ForegroundColor Red; exit 1 }
function Show-Msg($m) { Write-Host $m }

# ---- event folder: must live outside the repo -------------------------------------------
$extra = @($ForbiddenText)
$evFiles = @{}
if ($EventDir) {
    if (-not (Test-Path -LiteralPath $EventDir -PathType Container)) { Fail "EventDir not found: $EventDir" }
    $ev = (Resolve-Path -LiteralPath $EventDir).Path
    if ($ev.TrimEnd('\') -eq $root.TrimEnd('\') -or $ev.StartsWith($root.TrimEnd('\') + '\', [StringComparison]::OrdinalIgnoreCase)) {
        Fail 'EventDir is inside the repository. Keep event data outside it so it can never be committed.'
    }
    foreach ($n in 'EVENT-INFO.md', 'TEAM-RULES.md', 'manual.zh-TW.md') {
        $p = Join-Path $ev $n
        if (Test-Path -LiteralPath $p) { $evFiles[$n] = $p }
    }
    $fb = Join-Path $ev 'forbidden.txt'
    if (Test-Path -LiteralPath $fb) { $extra += @(Get-Content -LiteralPath $fb -Encoding UTF8 | Where-Object { $_.Trim() }) }
    Show-Msg ('event files: ' + ($(if ($evFiles.Count) { ($evFiles.Keys | Sort-Object) -join ', ' } else { '(none)' })))
}

# ---- staging ---------------------------------------------------------------------------
$work = Join-Path ([IO.Path]::GetTempPath()) ('ctfkit-build-' + [Guid]::NewGuid().ToString('N').Substring(0, 8))
$kit = Join-Path $work 'ctf-teammate-kit'
$ws = Join-Path $work 'workspace'
New-Item -ItemType Directory -Force -Path $kit, $ws | Out-Null

function Normalize-Copy([string]$from, [string]$to) {
    # text files: LF (workspace, Kali scripts) or CRLF (.ps1/.bat); binary files are copied as they are
    $bytes = [IO.File]::ReadAllBytes($from)
    New-Item -ItemType Directory -Force -Path (Split-Path $to) | Out-Null
    if ($bytes -contains 0) { [IO.File]::WriteAllBytes($to, $bytes); return }
    $t = [Text.Encoding]::UTF8.GetString($bytes)
    $hasBom = $bytes.Length -ge 3 -and $bytes[0] -eq 0xEF -and $bytes[1] -eq 0xBB -and $bytes[2] -eq 0xBF
    $t = $t.TrimStart([char]0xFEFF) -replace "`r`n", "`n"
    if ($to -match '\.(ps1|bat)$') { $t = $t -replace "`n", "`r`n" }
    [IO.File]::WriteAllText($to, $t, (New-Object System.Text.UTF8Encoding($hasBom)))
}
function Copy-Tree([string]$from, [string]$to) {
    foreach ($f in (Get-ChildItem -LiteralPath $from -Recurse -File -Force)) {
        $rel = $f.FullName.Substring($from.Length).TrimStart('\')
        Normalize-Copy $f.FullName (Join-Path $to $rel)
    }
}

# 1. installer
foreach ($n in 'install.bat', 'install-extras.bat', 'preflight.bat', 'install.ps1') { Normalize-Copy (Join-Path $here $n) (Join-Path $kit $n) }
Copy-Tree (Join-Path $here 'kali') (Join-Path $kit 'kali')
Copy-Tree (Join-Path $here 'windows') (Join-Path $kit 'windows')
Normalize-Copy (Join-Path $here 'README.md') (Join-Path $kit 'README.md')

# 2. workspace source of the installer (Kali side scripts, templates, docs)
Copy-Tree (Join-Path $here 'workspace') $ws

# 3. the kit's own content: one copy, taken from the repo at build time
$rk = Join-Path $root 'rangekit\ctf'
Copy-Tree (Join-Path $rk 'cheatsheets') (Join-Path $ws 'templates\cheatsheets')
foreach ($n in 'crypto_helpers.py', 'pwn_exploit.py', 'web_session.py') { Normalize-Copy (Join-Path $rk "templates\$n") (Join-Path $ws "templates\$n") }
Normalize-Copy (Join-Path $rk 'workspace\writeup-template.md') (Join-Path $ws 'templates\writeup-template.md')
Normalize-Copy (Join-Path $rk 'workspace\BOARD.md') (Join-Path $ws 'BOARD.md')
Normalize-Copy (Join-Path $rk 'workspace\tools\ctfd.py') (Join-Path $ws 'tools\ctfd.py')
Normalize-Copy (Join-Path $rk 'workspace\ctfd.env.example') (Join-Path $ws 'ctfd.env.example')
Copy-Tree (Join-Path $rk 'workspace\.claude\skills\ctf-scenario') (Join-Path $ws '.claude\skills\ctf-scenario')
foreach ($d in (Get-ChildItem (Join-Path $root 'skills') -Directory | Where-Object { $_.Name -like 'ctf-*' } | Sort-Object Name)) {
    Copy-Tree $d.FullName (Join-Path $ws ('.claude\skills\' + $d.Name))
}

# ctf-misc teaches flag submission through the platform API (ctfd-navigation.md): leave it out, keep the rest unchanged
$misc = Join-Path $ws '.claude\skills\ctf-misc'
Remove-Item -LiteralPath (Join-Path $misc 'ctfd-navigation.md') -Force -ErrorAction SilentlyContinue
$mp = Join-Path $misc 'SKILL.md'
$m = [IO.File]::ReadAllText($mp, [Text.Encoding]::UTF8)
$m = [regex]::Replace($m, '(?m)^- \[ctfd-navigation\.md\].*\r?\n', '')
$m = [regex]::Replace($m, '(?s)## CTFd Platform Navigation \(No Browser\).*?(?=\n## |\z)', "## Platform access`n`nPlatform access and flag submission are not part of this kit's skills: follow ``docs/EVENT-INFO.md`` and submit flags by hand.`n")
[IO.File]::WriteAllText($mp, $m, $utf8)

# 4. event files (or the generic templates already in the workspace)
foreach ($n in 'EVENT-INFO.md', 'TEAM-RULES.md') { if ($evFiles.ContainsKey($n)) { Normalize-Copy $evFiles[$n] (Join-Path $ws "docs\$n") } }
$manualSrc = if ($evFiles.ContainsKey('manual.zh-TW.md')) { $evFiles['manual.zh-TW.md'] } else { Join-Path $here 'docs\manual.zh-TW.md' }
Normalize-Copy $manualSrc (Join-Path $kit 'manual.zh-TW.md')

# 5. NOTICE: third-party content and what the build changed
$notice = @(
    '# Third-party content in this kit',
    '',
    '- ctf-* skills (ctf-ai-ml, ctf-crypto, ctf-forensics, ctf-malware, ctf-misc, ctf-osint, ctf-pwn, ctf-reverse, ctf-web, ctf-writeup):',
    '  https://github.com/ljagiello/ctf-skills, MIT, Copyright (c) 2026 Lukasz Jagiello. Each skill folder carries its LICENSE.',
    '  Change made by the build: ctf-misc/ctfd-navigation.md (platform API incl. flag submission) is left out and its index line',
    '  and section are replaced by a pointer to docs/EVENT-INFO.md. Nothing else in the skills is modified.',
    '- ctf-scenario skill: written by star2643 (https://github.com/star2643). All rights retained by the author, distributed here with',
    '  the author''s written permission. It is NOT covered by this repository''s MIT licence. See .claude/skills/ctf-scenario/NOTICE.md.',
    '- Everything else: sec-range-kit (MIT).',
    '- Tools the installer downloads at install time (Kali packages, pwndbg, Ghidra, HexStrike, ...) keep their own licences.'
) -join "`n"
[IO.File]::WriteAllText((Join-Path $ws '.claude\skills\NOTICE.md'), $notice + "`n", $utf8)
[IO.File]::WriteAllText((Join-Path $kit 'NOTICE.md'), $notice + "`n", $utf8)

# ---- scan ------------------------------------------------------------------------------
# rules flagged $true also apply to the third-party ctf-* skills (their text holds example passwords / emails on purpose)
$rules = @(
    @('private key', '-----BEGIN [A-Z ]*PRIVATE KEY-----', $true),
    @('PrivateKey =', '(?i)PrivateKey\s*=', $false),
    @('password =', '(?i)\bpassword\s*=\s*\S', $false),
    @('api key / token value', '(?i)\b(api[_-]?key|secret|CTF_TOKEN)\s*=\s*[A-Za-z0-9_\-]{12,}', $false),
    @('Anthropic key', 'sk-ant-[A-Za-z0-9_\-]{8,}', $true),
    @('GitHub token', 'gh[pousr]_[A-Za-z0-9]{20,}', $true),
    @('AWS key id', '\bAKIA[0-9A-Z]{16}\b', $true),
    @('personal Windows path', '(?i)C:\\Users\\(?!<|Public\b|Default\b|%|\$)[A-Za-z0-9_.-]+', $false),
    @('personal email', '(?i)[A-Za-z0-9._%+-]+@(gmail|outlook|hotmail|yahoo)\.com', $false)
)
$names = @($env:USERNAME, (Split-Path $env:USERPROFILE -Leaf)) | Where-Object { $_ -and $_.Length -ge 4 } | Select-Object -Unique
foreach ($n in $names) { $rules += , @('this user name', ('(?i)\b' + [regex]::Escape($n) + '\b'), $true) }
foreach ($x in $extra) { $rules += , @('forbidden text', [regex]::Escape($x), $true) }
$rules += , @('repo checkout path', [regex]::Escape($root), $true)

$hits = New-Object System.Collections.Generic.List[string]
$badExt = '\.(conf|pem|key|pfx|ovpn|p12)$'
foreach ($base in $kit, $ws) {
    foreach ($f in (Get-ChildItem -LiteralPath $base -Recurse -File -Force)) {
        $rel = $f.FullName.Substring($work.Length + 1)
        if ($f.Name -match $badExt) { $hits.Add("$rel : forbidden file type"); continue }
        $bytes = [IO.File]::ReadAllBytes($f.FullName)
        if ($bytes -contains 0) { continue }
        $text = [Text.Encoding]::UTF8.GetString($bytes)
        $third = $f.FullName -match '\\\.claude\\skills\\ctf-[a-z-]+\\' -and $f.FullName -notmatch 'ctf-scenario'
        foreach ($r in $rules) {
            if ($third -and -not $r[2]) { continue }
            if ([regex]::IsMatch($text, $r[1])) { $hits.Add("$rel : $($r[0])") }
        }
    }
}
if ($hits.Count) {
    $hits | Sort-Object -Unique | ForEach-Object { Show-Msg ('  SCAN HIT  ' + $_) }
    Remove-Item -LiteralPath $work -Recurse -Force
    Fail ('secret / personal-data scan found ' + $hits.Count + ' hit(s); nothing was written')
}
Show-Msg ('scan clean: ' + @(Get-ChildItem -LiteralPath $kit, $ws -Recurse -File -Force).Count + ' files checked')
if ($ScanOnly) { Remove-Item -LiteralPath $work -Recurse -Force; exit 0 }

# ---- workspace.tar.gz (sorted, fixed mtime, no gzip timestamp) --------------------------
if (-not (Get-Command tar.exe -ErrorAction SilentlyContinue)) { Fail 'tar.exe not found (Windows 10 1803+ ships it)' }
$wsFiles = Get-ChildItem -LiteralPath $ws -Recurse -File -Force
foreach ($f in $wsFiles) { $f.LastWriteTimeUtc = $stamp.UtcDateTime }
$list = Join-Path $work 'tar-list.txt'
$names = $wsFiles | ForEach-Object { $_.FullName.Substring($ws.Length + 1) -replace '\\', '/' } | Sort-Object { $_ } -CaseSensitive
[IO.File]::WriteAllText($list, (($names -join "`n") + "`n"), $utf8)
$tgz = Join-Path $kit 'workspace.tar.gz'
Push-Location $ws
try { & tar.exe --format ustar --options '!timestamp' -czf $tgz -T $list } finally { Pop-Location }
if ($LASTEXITCODE -ne 0) { Fail 'tar failed' }

# ---- SHA256 + zip ----------------------------------------------------------------------
$entries = Get-ChildItem -LiteralPath $kit -Recurse -File -Force | ForEach-Object {
    [pscustomobject]@{ Rel = ('ctf-teammate-kit/' + ($_.FullName.Substring($kit.Length + 1) -replace '\\', '/')); Path = $_.FullName }
} | Sort-Object { $_.Rel } -CaseSensitive
$sha = ($entries | ForEach-Object { (Get-FileHash -LiteralPath $_.Path -Algorithm SHA256).Hash.ToLower() + '  ' + $_.Rel.Substring('ctf-teammate-kit/'.Length) }) -join "`n"
[IO.File]::WriteAllText((Join-Path $kit 'SHA256.txt'), $sha + "`n", $utf8)
$entries = @($entries) + [pscustomobject]@{ Rel = 'ctf-teammate-kit/SHA256.txt'; Path = (Join-Path $kit 'SHA256.txt') }
$entries = $entries | Sort-Object { $_.Rel } -Unique -CaseSensitive

New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$zip = Join-Path $OutDir 'ctf-teammate-kit.zip'
if (Test-Path -LiteralPath $zip) { Remove-Item -LiteralPath $zip -Force }
Add-Type -AssemblyName System.IO.Compression
$fs = [IO.File]::Open($zip, [IO.FileMode]::CreateNew)
$za = New-Object IO.Compression.ZipArchive($fs, [IO.Compression.ZipArchiveMode]::Create)
try {
    foreach ($e in $entries) {
        $ze = $za.CreateEntry($e.Rel, [IO.Compression.CompressionLevel]::Optimal)
        $ze.LastWriteTime = $stamp
        $in = [IO.File]::OpenRead($e.Path)
        $out = $ze.Open()
        try { $in.CopyTo($out) } finally { $out.Dispose(); $in.Dispose() }
    }
} finally { $za.Dispose(); $fs.Dispose() }
Remove-Item -LiteralPath $work -Recurse -Force

$h = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLower()
Show-Msg ('wrote ' + $zip)
Show-Msg ('entries: ' + @($entries).Count + '   sha256: ' + $h)
