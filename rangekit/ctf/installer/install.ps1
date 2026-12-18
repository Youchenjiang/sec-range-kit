# Teammate installer of sec-range-kit (rangekit\ctf\installer). Originally written as a standalone one-click installer;
# it has no dependency outside this repository.
<#
CTF 工作區安裝程式（Windows 端）— 分兩層、可重複執行
  核心層（預設）：事前檢查 → WSL2 + Kali → 精簡工具（pwntools / z3 / pycryptodome / gdb+pwndbg / checksec /
                  ROPgadget / one_gadget / patchelf / binwalk / sqlmap / ffuf）→ Claude Code → 工作區 →
                  VS Code → 桌面啟動器。目標：一般網路 20 分鐘內可開始解題。
  選配層（-ExtrasOnly）：完整 apt 清單、HexStrike、Ghidra、Go 工具、Docker Desktop、Sage 與基底映像檔。
                  可以晚點再裝、放著跑；任何一項失敗都不會影響核心。

用法：雙擊 install.bat（核心）；雙擊 install-extras.bat（選配）；雙擊 preflight.bat（只檢查，不安裝）。
可重複執行：已完成的步驟會略過。需要重新開機時，登入後會自動接續。

參數
  -PreflightOnly          只做事前檢查
  -ExtrasOnly             只裝選配層（需先完成核心）
  -WithExtras             核心裝完後接著裝選配層
  -NoDocker               選配層不裝 Docker Desktop、不拉映像檔
  -SkipVSCode             不裝 VS Code
  -KaliUser <名稱>        Kali 使用者名稱（預設：Windows 使用者名稱轉小寫英數；不行就用 ctf）
  -WorkspaceName <名稱>   工作區資料夾名稱，位於 Kali 的 ~/ctf/<名稱>（預設 workspace）
  -DistroName <名稱>      WSL 發行版名稱（預設 kali-linux）
  -PlatformUrl <網址>     選填：桌面啟動器會對這個網址送一個 HEAD 請求確認 VPN／網路（不給就不檢查）
  -SkipPassword           不設定 Kali 密碼（測試用）
  -Yes                    不詢問直接開始
#>
[CmdletBinding()]
param(
  [string]$KaliUser = '',
  [string]$WorkspaceName = 'workspace',
  [string]$DistroName = 'kali-linux',
  [string]$PlatformUrl = '',
  [switch]$PreflightOnly,
  [switch]$ExtrasOnly,
  [switch]$WithExtras,
  [switch]$NoDocker,
  [switch]$SkipVSCode,
  [switch]$SkipPassword,
  [switch]$Resume,
  [switch]$Yes
)
$ErrorActionPreference = 'Continue'
$ProgressPreference = 'SilentlyContinue'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { Write-Verbose $_.Exception.Message }
$env:WSL_UTF8 = '1'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $env:SystemDrive\
$KitDir = Join-Path $env:ProgramData 'ctf-kit'          # ASCII-only working copy (user names may be non-ASCII)
$PkgDir = Join-Path $KitDir 'pkg'
$LogDir = Join-Path $KitDir 'logs'
New-Item -ItemType Directory -Force $LogDir | Out-Null
$LogFile = Join-Path $LogDir 'install.log'
$RunOnceKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce'
$Results = New-Object System.Collections.ArrayList
$Checks = New-Object System.Collections.ArrayList

# ------------------------------------------------------------------ helpers
function Say($msg, $color = 'Gray') { Write-Host $msg -ForegroundColor $color; try { Add-Content -Path $LogFile -Value ("{0} {1}" -f (Get-Date -Format 'HH:mm:ss'), $msg) -Encoding UTF8 } catch { Write-Verbose $_.Exception.Message } }
function Head($msg) { Say ''; Say ("=== {0} ===" -f $msg) 'Cyan' }
function Note($name, $status, $detail = '') {   # status: OK / FAIL / SKIP / WARN
  [void]$Results.Add([pscustomobject]@{ Step = $name; Status = $status; Detail = $detail })
  $tag = @{ OK = '[ OK ]'; FAIL = '[FAIL]'; SKIP = '[SKIP]'; WARN = '[WARN]' }[$status]
  $col = @{ OK = 'Green'; FAIL = 'Red'; SKIP = 'DarkGray'; WARN = 'Yellow' }[$status]
  Say ("{0} {1} {2}" -f $tag, $name, $detail) $col
}
function Test-Admin { ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator) }
function Invoke-Wsl { param([string[]]$WslArgs) & wsl.exe @WslArgs 2>&1 | ForEach-Object { ("$_" -replace "`0", '').Trim() } }
function Last-Match($lines, $pattern) { @($lines) | Where-Object { "$_" -match $pattern } | Select-Object -Last 1 }
function Get-Distros { (& wsl.exe -l -q 2>$null) | ForEach-Object { ("$_" -replace "`0", '').Trim() } | Where-Object { $_ } }
function To-WslPath([string]$p) { $full = (Resolve-Path -LiteralPath $p).Path; '/mnt/' + $full.Substring(0, 1).ToLower() + ($full.Substring(2) -replace '\\', '/') }
function Add-Check($name, $level, $detail, $action = '') { [void]$Checks.Add([pscustomobject]@{ Name = $name; Level = $level; Detail = $detail; Action = $action }) }
function Retry([int]$Times, [scriptblock]$Block) {
  for ($i = 1; $i -le $Times; $i++) { $r = & $Block; if ($r) { return $true }; if ($i -lt $Times) { Say "  第 $i 次失敗，稍後重試…" 'Yellow'; Start-Sleep -Seconds (4 * $i) } }
  return $false
}
function Test-Url([string]$Url) {   # one HEAD request; any HTTP answer (even 403/405) means the host is reachable
  try { $r = Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing -TimeoutSec 12 -ErrorAction Stop; return [pscustomobject]@{ Ok = $true; Info = [int]$r.StatusCode } }
  catch { if ($_.Exception.Response) { return [pscustomobject]@{ Ok = $true; Info = [int]$_.Exception.Response.StatusCode } } else { return [pscustomobject]@{ Ok = $false; Info = $_.Exception.Message } } }
}
function Explain-WslError([string]$text) {
  if ($text -match '0x80370102|virtualization|虛擬化|BIOS') { return '電腦的虛擬化沒開：重開機進 BIOS/UEFI，開啟 Intel VT-x / AMD-V（SVM Mode）。若是虛擬機，要啟用巢狀虛擬化。' }
  if ($text -match '0x8007019e|0x80070003|WSL_E_WSL_OPTIONAL_COMPONENT_REQUIRED|optional component') { return 'WSL 的 Windows 功能還沒啟用或需要重新開機：請先重新開機，再執行一次 install.bat。' }
  if ($text -match '0x80072ee7|0x80072efd|0x80072ee2|timed out|timeout|無法連線|network') { return '下載連不上（網路或代理）：確認網路正常、公司/學校網路可能擋 Microsoft Store 與 GitHub；換手機熱點試試。' }
  if ($text -match '0x80070005|Access is denied|存取被拒') { return '權限不足：用「系統管理員」身分再執行一次。' }
  if ($text -match '0x800701bc|kernel|核心') { return 'WSL 核心太舊：以系統管理員開 PowerShell 執行「wsl --update」，再重試。' }
  return ''
}
function Get-CodeCmd { @((Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\bin\code.cmd'), (Join-Path $env:ProgramFiles 'Microsoft VS Code\bin\code.cmd')) | Where-Object { Test-Path $_ } | Select-Object -First 1 }
function New-Shortcut($Path, $Target, $Arguments, $WorkDir, $Desc) {
  $sh = New-Object -ComObject WScript.Shell; $s = $sh.CreateShortcut($Path)
  $s.TargetPath = $Target; $s.Arguments = $Arguments; $s.WorkingDirectory = $WorkDir; $s.Description = $Desc
  $s.IconLocation = "$env:SystemRoot\System32\shell32.dll,13"; $s.Save()
}
function Test-WslReady {
  if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { return $false }
  $out = & wsl.exe --status 2>&1 | ForEach-Object { ("$_" -replace "`0", '') }
  return ($LASTEXITCODE -eq 0 -or ("$out" -match 'Default Version|預設版本|默认版本'))
}
function Request-Reboot($why) {
  $argText = "-NoProfile -ExecutionPolicy Bypass -File `"$PkgDir\install.ps1`" -Resume -Yes -KaliUser $KaliUser -WorkspaceName $WorkspaceName -DistroName $DistroName"
  if ($PlatformUrl) { $argText += " -PlatformUrl `"$PlatformUrl`"" }
  if ($NoDocker) { $argText += ' -NoDocker' }; if ($SkipVSCode) { $argText += ' -SkipVSCode' }; if ($SkipPassword) { $argText += ' -SkipPassword' }; if ($WithExtras) { $argText += ' -WithExtras' }
  New-Item -Path $RunOnceKey -Force | Out-Null
  Set-ItemProperty -Path $RunOnceKey -Name 'CTFKitInstaller' -Value ("powershell.exe $argText")
  Say ''; Say $why 'Yellow'
  Say '重新開機並登入後，安裝程式會自動開一個視窗接續。（也可以重開機後自己再雙擊 install.bat）' 'Yellow'
  $a = Read-Host '現在重新開機嗎？請先存好其他工作 (Y/N)'
  if ($a -match '^[Yy]') { Restart-Computer -Force } else { Say '請自行重新開機；登入後安裝會自動接續。' 'Yellow' }
  exit 0
}

# ------------------------------------------------------------------ package copy (ASCII path, LF endings, unblocked)
function Copy-Package {
  if ((Resolve-Path -LiteralPath $Here).Path -ieq (Resolve-Path -LiteralPath $PkgDir -ErrorAction SilentlyContinue).Path) { return $true }
  foreach ($need in 'kali\setup-core.sh', 'kali\lib.sh', 'kali\init-user.sh', 'workspace.tar.gz', 'windows\launch.ps1') {
    if (-not (Test-Path -LiteralPath (Join-Path $Here $need))) { Note '安裝包' 'FAIL' "缺少 $need。請先把整個 zip「解壓縮全部」再執行，不要直接在 zip 裡雙擊。"; return $false }
  }
  New-Item -ItemType Directory -Force $PkgDir | Out-Null
  Copy-Item -Path (Join-Path $Here '*') -Destination $PkgDir -Recurse -Force
  # CRLF breaks bash scripts ("bash\r: No such file"): force LF on everything Kali reads
  Get-ChildItem (Join-Path $PkgDir 'kali') -File | Where-Object { $_.Extension -in '.sh', '.txt' } | ForEach-Object {
    $b = [IO.File]::ReadAllBytes($_.FullName)
    if ($b -contains 13) { [IO.File]::WriteAllBytes($_.FullName, [byte[]]@($b | Where-Object { $_ -ne 13 })) }
  }
  Get-ChildItem $PkgDir -Recurse -File | ForEach-Object { try { Unblock-File -LiteralPath $_.FullName } catch { Write-Verbose $_.Exception.Message } }
  return $true
}

# ------------------------------------------------------------------ preflight
function Test-PreflightPackage {
  if ($Here -match '\\Temp\\Temp\d+_|\.zip\\') { Add-Check '安裝包位置' 'FAIL' "目前在 zip 裡面：$Here" '先對 zip 按右鍵「解壓縮全部」，再從解壓縮後的資料夾執行。' }
  else { Add-Check '安裝包位置' 'OK' $Here }
  if ($Here -match '[^\x00-\x7F]' -or $env:USERNAME -match '[^\x00-\x7F]') { Add-Check '路徑 / 使用者名稱' 'OK' '含非英文字元：安裝程式會改用 C:\ProgramData\ctf-kit，Kali 使用者名稱自動取英數字' }
  if ($ExecutionContext.SessionState.LanguageMode -ne 'FullLanguage') { Add-Check 'PowerShell 模式' 'FAIL' "語言模式是 $($ExecutionContext.SessionState.LanguageMode)（被公司原則限制）" '這台電腦被管理員限制執行腳本，請換一台個人電腦。' }
}
function Test-PreflightSystem {
  try { $os = Get-CimInstance Win32_OperatingSystem; $build = [int]$os.BuildNumber; $cap = $os.Caption } catch { $build = [Environment]::OSVersion.Version.Build; $cap = 'Windows' }
  if ($build -lt 19041) { Add-Check 'Windows 版本' 'FAIL' "$cap（組建 $build）太舊" 'WSL2 需要 Windows 10 2004（19041）以上或 Windows 11：請先 Windows Update。' } else { Add-Check 'Windows 版本' 'OK' "$cap 組建 $build" }
  $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
  if ($arch -eq 'AMD64') { Add-Check 'CPU 架構' 'OK' 'x64' } else { Add-Check 'CPU 架構' 'WARN' $arch '這個安裝包針對 x64；ARM 電腦 pwndbg 與部分工具可能裝不起來。' }
}
function Test-PreflightVirtualization {
  try {
    $virt = (Get-CimInstance Win32_Processor | Select-Object -First 1).VirtualizationFirmwareEnabled
    $hyper = (Get-CimInstance Win32_ComputerSystem).HypervisorPresent
    if ($virt -or $hyper) { Add-Check '虛擬化' 'OK' $(if ($hyper) { 'Hypervisor 已在執行' } else { 'BIOS 已開啟' }) }
    else { Add-Check '虛擬化' 'WARN' '偵測不到（可能沒開）' '若稍後 WSL 啟動失敗：重開機進 BIOS/UEFI 開 Intel VT-x 或 AMD-V（SVM）。虛擬機請開巢狀虛擬化。' }
  } catch { Add-Check '虛擬化' 'WARN' '無法偵測' '' }
}
function Test-PreflightResources([bool]$ForExtras) {
  try { $free = [math]::Round((Get-PSDrive -Name $env:SystemDrive.TrimEnd(':')).Free / 1GB) } catch { $free = -1 }
  $need = if ($ForExtras) { 60 } else { 20 }
  if ($free -ge 0 -and $free -lt ($need - 10)) { Add-Check '磁碟空間' 'FAIL' "系統碟剩 $free GB" "至少要 $need GB（核心約 8 GB，選配約再 50 GB）：先清出空間。" }
  elseif ($free -ge 0 -and $free -lt $need) { Add-Check '磁碟空間' 'WARN' "系統碟剩 $free GB" "建議 $need GB 以上。" }
  else { Add-Check '磁碟空間' 'OK' "系統碟剩 $free GB" }
  try { $ram = [math]::Round((Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory / 1GB); if ($ram -lt 8) { Add-Check '記憶體' 'WARN' "$ram GB" '8 GB 以下會偏慢，解題時關掉瀏覽器多餘分頁。' } else { Add-Check '記憶體' 'OK' "$ram GB" } } catch { Write-Verbose $_.Exception.Message }
  if ((Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending') -or (Test-Path 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired')) {
    Add-Check '待重新開機' 'WARN' 'Windows 有更新等待重開機' '先重開機再安裝，可避免 WSL 安裝卡住。' }
}
function Test-PreflightTools {
  if (Get-Command winget.exe -ErrorAction SilentlyContinue) { Add-Check 'winget' 'OK' '可用' } else { Add-Check 'winget' 'WARN' '找不到' '到 Microsoft Store 搜尋「App Installer」更新。沒有 winget 時 VS Code 會改用官方安裝檔直接下載；Docker Desktop 則需要手動安裝。' }
  if (Test-WslReady) {
    $d = @(Get-Distros)
    Add-Check 'WSL' 'OK' ('已啟用；發行版：' + $(if ($d) { $d -join ', ' } else { '（無）' }))
    if ($d -contains $DistroName) { Add-Check "發行版 $DistroName" 'OK' '已存在，會沿用（不會重灌）' }
  } else { Add-Check 'WSL' 'WARN' '尚未啟用' '安裝程式會啟用（會跳一次 UAC 要你按「是」），然後要重新開機一次。' }
  if (Get-CodeCmd) { Add-Check 'VS Code' 'OK' '已安裝' } else { Add-Check 'VS Code' 'OK' '未安裝（核心層會裝）' }
  if (Test-Path (Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe')) { Add-Check 'Docker Desktop' 'OK' '已安裝' } else { Add-Check 'Docker Desktop' 'OK' '未安裝（選配層才裝）' }
}
function Test-PreflightNetwork {
  $net = @(); foreach ($u in 'https://github.com', 'http://http.kali.org', 'https://downloads.claude.ai') { $r = Test-Url $u; if (-not $r.Ok) { $net += "$u ($($r.Info))" } }
  if ($net.Count -eq 0) { Add-Check '網路' 'OK' 'GitHub / Kali 套件庫 / Claude 下載站都連得到' }
  else { Add-Check '網路' 'FAIL' ('連不到：' + ($net -join '；')) '檢查網路、代理或防火牆；公司/學校網路可能擋掉。換手機熱點試試。若 VPN 全流量轉發也可能影響，先斷開再裝。' }
  Add-Check '權限' 'OK' $(if (Test-Admin) { '目前是系統管理員' } else { '一般使用者（需要時會跳 UAC）' })
}
function Show-PreflightResult {
  foreach ($c in $Checks) {
    $col = @{ OK = 'Green'; WARN = 'Yellow'; FAIL = 'Red' }[$c.Level]
    Say ("{0} {1}：{2}" -f @{ OK = '[ OK ]'; WARN = '[WARN]'; FAIL = '[FAIL]' }[$c.Level], $c.Name, $c.Detail) $col
  }
  $todo = @($Checks | Where-Object { $_.Level -ne 'OK' -and $_.Action })
  if ($todo.Count) { Say ''; Say '需要你處理 / 注意：' 'Yellow'; foreach ($c in $todo) { Say ("  - {0}：{1}" -f $c.Name, $c.Action) 'Yellow' } }
}
function Invoke-Preflight([switch]$ForExtras) {
  Head '事前檢查'
  $Checks.Clear()
  Test-PreflightPackage
  Test-PreflightSystem
  Test-PreflightVirtualization
  Test-PreflightResources ([bool]$ForExtras)
  Test-PreflightTools
  Test-PreflightNetwork
  Show-PreflightResult
  return (@($Checks | Where-Object { $_.Level -eq 'FAIL' }).Count -eq 0)
}

# ------------------------------------------------------------------ WSL + distro
function Enable-WslFeatures {
  $done = $false
  try { $p = Start-Process wsl.exe -ArgumentList '--install', '--no-distribution' -Verb RunAs -Wait -PassThru -ErrorAction Stop; $done = ($p.ExitCode -eq 0) } catch { Say '沒有取得系統管理員權限（或你按了「否」）。' 'Red' }
  if ($done) { return $true }
  Say '改用 DISM 啟用 Windows 功能…'
  try {
    $cmd = 'dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart; dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart'
    $p = Start-Process powershell.exe -ArgumentList '-NoProfile', '-Command', $cmd -Verb RunAs -Wait -PassThru -WindowStyle Hidden -ErrorAction Stop
    return ($p.ExitCode -in 0, 3010)
  } catch { Write-Verbose $_.Exception.Message; return $false }
}
function Enable-Wsl {
  Head 'WSL2'
  if (Test-WslReady) { & wsl.exe --set-default-version 2 2>&1 | Out-Null; Note 'WSL2' 'OK' '已啟用'; return $true }
  Say '正在啟用 WSL。會跳出 Windows 的「使用者帳戶控制」視窗，請按「是」。' 'Yellow'
  if (-not (Enable-WslFeatures)) { Note 'WSL2' 'FAIL' '無法啟用。請用「系統管理員」開 PowerShell 執行：wsl --install --no-distribution，重開機後再跑 install.bat。'; return $false }
  if (Test-WslReady) { Note 'WSL2' 'OK' '已啟用（不需重開機）'; return $true }
  Note 'WSL2' 'WARN' '功能已啟用，需要重新開機'
  Request-Reboot '已啟用 WSL 所需的 Windows 功能，必須重新開機才能繼續。'
}
function Install-KaliImage {
  Say '正在下載並安裝 Kali Linux（約 1 GB，幾分鐘）…'
  $extra = @(@(), @('--web-download'), @('--web-download'))
  for ($i = 0; $i -lt 3 -and ((Get-Distros) -notcontains $DistroName); $i++) {
    if ($DistroName -eq 'kali-linux') { $a = @('--install', '-d', 'kali-linux', '--no-launch') + $extra[$i] } else { $a = @('--install', 'kali-linux', '--name', $DistroName, '--no-launch') + $extra[$i] }
    $out = Invoke-Wsl $a; $out | ForEach-Object { Say "  $_" }
    if ((Get-Distros) -notcontains $DistroName) {
      $hint = Explain-WslError ($out -join "`n"); if ($hint) { Say "  提示：$hint" 'Yellow' }
      if ($i -eq 0) { Say '  更新 WSL 後重試…'; Invoke-Wsl @('--update') | ForEach-Object { Say "  $_" } }
    }
  }
}
function Install-Distro {
  Head "Kali Linux（$DistroName）"
  if ((Get-Distros) -notcontains $DistroName) { Install-KaliImage }
  if ((Get-Distros) -notcontains $DistroName) { Note 'Kali 發行版' 'FAIL' '安裝失敗。若剛啟用 WSL 請重開機；或手動執行「wsl --install -d kali-linux」看錯誤訊息，把畫面貼給負責人（隊長）。'; return $false }
  $rootId = Last-Match (Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--', 'id', '-u')) '^\d+$'
  if ("$rootId" -ne '0') { Note 'Kali 發行版' 'FAIL' "無法以 root 進入 $DistroName。先手動執行一次「wsl -d $DistroName」完成初始化（可能要先設帳號，設完輸入 exit），再重新執行。"; return $false }
  Note 'Kali 發行版' 'OK'
  return $true
}
function Setup-KaliUser {
  $pkgWsl = To-WslPath $PkgDir
  $seen = Last-Match (Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--', 'bash', '-c', "test -f '$pkgWsl/kali/setup-core.sh' && echo PKG_VISIBLE")) '^PKG_VISIBLE$'
  if (-not $seen) { Note '安裝包' 'FAIL' "Kali 裡讀不到安裝包（$pkgWsl）。可能是 WSL 的 /mnt/c 自動掛載被關掉（/etc/wsl.conf 的 [automount]）。"; return $false }
  Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--', 'bash', "$pkgWsl/kali/init-user.sh", $KaliUser) | ForEach-Object { Say "  $_" }
  $uid = Last-Match (Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--', 'id', '-u', $KaliUser)) '^\d+$'
  if (-not $uid) { Note 'Kali 使用者' 'FAIL' "建立 $KaliUser 失敗"; return $false }
  $pwState = Last-Match (Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--', 'passwd', '-S', $KaliUser)) ("^" + [regex]::Escape($KaliUser) + "\s+\S")
  if (-not $SkipPassword -and "$pwState" -notmatch "^\S+\s+P\b") {
    Say ''; Say "請替 Kali 使用者「$KaliUser」設定一組密碼（之後用 sudo 才需要；輸入時畫面不會顯示任何字，這是正常的；要輸入兩次）：" 'Yellow'
    & wsl.exe -d $DistroName -u root -- passwd $KaliUser
  }
  & wsl.exe --terminate $DistroName 2>&1 | Out-Null
  if ($DistroName -eq 'kali-linux') { & wsl.exe --set-default kali-linux 2>&1 | Out-Null }
  Note 'Kali 使用者' 'OK' $KaliUser
  return $true
}
function Save-KaliLog($name) {
  try { Invoke-Wsl @('-d', $DistroName, '-u', 'root', '--', 'bash', '-c', 'tail -n 600 /var/log/ctf-install.log') | Set-Content -Path (Join-Path $LogDir $name) -Encoding UTF8 } catch { Write-Verbose $_.Exception.Message }
}

# ------------------------------------------------------------------ Windows side: VS Code, launcher
function Install-VSCodeWinget {
  if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) { return }
  Say '正在用 winget 安裝 VS Code…'
  [void](Retry 2 { & winget.exe install -e --id Microsoft.VisualStudioCode --accept-source-agreements --accept-package-agreements --silent 2>&1 | ForEach-Object { if ("$_".Trim()) { Add-Content -Path $LogFile -Value "  $_" -Encoding UTF8 } }; [bool](Get-CodeCmd) })
}
function Install-VSCodeDirect {
  Say 'winget 不可用或失敗，改直接下載官方安裝檔…'
  $exe = Join-Path $LogDir 'VSCodeUserSetup.exe'
  $url = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'https://update.code.visualstudio.com/latest/win32-arm64-user/stable' } else { 'https://update.code.visualstudio.com/latest/win32-x64-user/stable' }
  $got = Retry 3 { try { Invoke-WebRequest -Uri $url -OutFile $exe -UseBasicParsing -TimeoutSec 600; (Test-Path $exe) -and ((Get-Item $exe).Length -gt 50MB) } catch { $false } }
  if (-not $got) { return }
  $sig = Get-AuthenticodeSignature $exe
  if ($sig.Status -eq 'Valid' -and $sig.SignerCertificate.Subject -match 'Microsoft Corporation') {
    Start-Process $exe -ArgumentList '/VERYSILENT', '/NORESTART', '/MERGETASKS=!runcode' -Wait
  } else { Say "  安裝檔簽章不是 Microsoft（$($sig.Status)），已拒絕執行。" 'Red' }
}
function Install-VSCode {
  Head 'VS Code'
  if (-not (Get-CodeCmd)) { Install-VSCodeWinget }
  if (-not (Get-CodeCmd)) { Install-VSCodeDirect }
  $code = Get-CodeCmd
  if (-not $code) { Note 'VS Code' 'FAIL' '沒裝成功。不影響解題（可用終端機直接跑 claude）；稍後可到 https://code.visualstudio.com 自行安裝。'; return }
  Note 'VS Code' 'OK'
  & $code --install-extension ms-vscode-remote.remote-wsl --force 2>&1 | Out-Null
  $exts = & $code --list-extensions 2>$null
  if ($exts -contains 'ms-vscode-remote.remote-wsl') { Note 'VS Code 擴充套件' 'OK' 'Remote - WSL' } else { Note 'VS Code 擴充套件' 'WARN' 'Remote - WSL 沒裝上：開 VS Code 後在擴充套件搜尋「WSL」安裝' }
}
function Install-Launcher {
  Head '桌面啟動器'
  try {
    Copy-Item (Join-Path $PkgDir 'windows\launch.ps1') (Join-Path $KitDir 'launch.ps1') -Force
    $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $lnk = Join-Path ([Environment]::GetFolderPath('Desktop')) 'CTF 解題啟動器.lnk'
    New-Shortcut $lnk $ps ("-NoProfile -ExecutionPolicy Bypass -File `"$KitDir\launch.ps1`" -Distro $DistroName -Workspace $WorkspaceName" + $(if ($PlatformUrl) { " -PlatformUrl `"$PlatformUrl`"" } else { '' })) $KitDir '檢查環境、開啟工作區'
    Note '桌面啟動器' 'OK' $lnk
  } catch { Note '桌面啟動器' 'FAIL' $_.Exception.Message }
}

# ------------------------------------------------------------------ Docker Desktop (optional tier)
function Install-Docker {
  Head 'Docker Desktop（選配）'
  $dd = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'; $cli = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin\docker.exe'
  if (-not (Test-Path $dd)) {
    if (-not (Get-Command winget.exe -ErrorAction SilentlyContinue)) { Note 'Docker Desktop' 'SKIP' '沒有 winget；可自行到 docker.com 安裝，之後重跑 install-extras.bat'; return $false }
    Say '正在用 winget 安裝 Docker Desktop（會跳 UAC，請按「是」）…'
    [void](Retry 2 { & winget.exe install -e --id Docker.DockerDesktop --accept-source-agreements --accept-package-agreements 2>&1 | ForEach-Object { if ("$_".Trim()) { Add-Content -Path $LogFile -Value "  $_" -Encoding UTF8 } }; (Test-Path $dd) })
  }
  if (-not (Test-Path $dd)) { Note 'Docker Desktop' 'FAIL' '安裝失敗（可能需要系統管理員，或要重開機）。不影響核心；解題用不到時可略過。'; return $false }
  Note 'Docker Desktop' 'OK' '已安裝'
  $ready = $false
  if (Test-Path $cli) { & $cli info *> $null; if ($LASTEXITCODE -eq 0) { $ready = $true } }
  if (-not $ready) {
    Start-Process $dd
    Say '已開啟 Docker Desktop。第一次啟動請在它的視窗裡按 Accept 同意授權條款（登入與問卷可略過）。' 'Yellow'
    Say '等待 Docker 引擎啟動（最多 10 分鐘）…'
    for ($i = 0; $i -lt 120 -and -not $ready; $i++) { Start-Sleep -Seconds 5; if (Test-Path $cli) { & $cli info *> $null; if ($LASTEXITCODE -eq 0) { $ready = $true } } }
  }
  if (-not $ready) { Note 'Docker 引擎' 'WARN' '10 分鐘內沒有啟動；映像檔稍後在工作區執行 ./up.sh 後補拉（重跑 install-extras.bat）'; return $false }
  $inKali = Last-Match (Invoke-Wsl @('-d', $DistroName, '--', 'bash', '-lc', 'docker version --format ok 2>/dev/null')) '^ok$'
  if (-not $inKali) {
    Say "Docker 引擎已啟動，但 $DistroName 裡還不能用 docker。" 'Yellow'
    Say "請到 Docker Desktop → Settings → Resources → WSL integration，打開 $DistroName 後按 Apply & restart。" 'Yellow'
    if (-not $Yes) { Read-Host '設定好後按 Enter 繼續（要略過也直接按 Enter）' | Out-Null }
    $inKali = Last-Match (Invoke-Wsl @('-d', $DistroName, '--', 'bash', '-lc', 'docker version --format ok 2>/dev/null')) '^ok$'
  }
  if ($inKali) { Note 'Docker 引擎' 'OK' "Kali 內可用" } else { Note 'Docker 引擎' 'WARN' "Kali 內還不能用 docker（WSL integration 沒開）；映像檔會略過" }
  return [bool]$inKali
}

# ------------------------------------------------------------------ summary
function Show-Summary($tier) {
  Head "安裝結果（$tier）"
  foreach ($r in $Results) { $col = @{ OK = 'Green'; FAIL = 'Red'; SKIP = 'DarkGray'; WARN = 'Yellow' }[$r.Status]; Say ("  {0} {1} {2}" -f @{ OK = '[ OK ]'; FAIL = '[FAIL]'; SKIP = '[SKIP]'; WARN = '[WARN]' }[$r.Status], $r.Step, $r.Detail) $col }
  $nf = @($Results | Where-Object { $_.Status -eq 'FAIL' }).Count
  Say ''
  Say "Windows 端紀錄：$LogFile" 'Gray'
  Say "Kali 端紀錄：\\wsl.localhost\$DistroName\var\log\ctf-install.log（複本：$LogDir）" 'Gray'
  Say "工作區（檔案總管）：\\wsl.localhost\$DistroName\home\$KaliUser\ctf\$WorkspaceName" 'Gray'
  if ($nf -gt 0) { Say ''; Say "有 $nf 項失敗。直接再雙擊一次 install.bat 就會從失敗處補裝（已完成的會略過）；仍失敗就把上面 [FAIL] 那幾行截圖給負責人。" 'Yellow' }
  return $nf
}

# ================================================================== main
if ($KaliUser -eq '') { $KaliUser = ($env:USERNAME.ToLower() -replace '[^a-z0-9_-]', '') }
if ($KaliUser -notmatch '^[a-z_][a-z0-9_-]{0,30}$') { $KaliUser = 'ctf' }
if ($WorkspaceName -notmatch '^[A-Za-z0-9._-]+$') { Say '工作區名稱只能用英數字、點、底線、連字號。' 'Red'; exit 2 }

Head 'CTF 隊員安裝包'
Say "Kali 使用者：$KaliUser　工作區：~/ctf/$WorkspaceName　WSL 發行版：$DistroName"
if ($PreflightOnly) { $ok = Invoke-Preflight -ForExtras:$ExtrasOnly; if ($ok) { Say ''; Say '檢查完成：沒有擋住安裝的問題。' 'Green'; exit 0 } else { Say ''; Say '有 [FAIL] 項目：請先處理再安裝。' 'Red'; exit 1 } }

if (-not $Yes -and -not $Resume) {
  Say ''
  if ($ExtrasOnly) {
    Say '將會安裝「選配層」：完整 apt 工具清單、HexStrike、Ghidra、Go 工具、Docker Desktop 與 Sage 映像檔等。'
    Say '下載量很大（約 15–20 GB），可能要 1 小時以上；可以放著跑、同時繼續解題。每一項各自獨立，失敗不影響核心。'
    if (-not $NoDocker) { Say '包含 Docker Desktop：第一次啟動要在它的視窗同意授權條款。' }
  } else {
    Say '將會安裝「核心層」（約 8 GB 磁碟、10–20 分鐘）：'
    Say '  1. 啟用 WSL2 並安裝 Kali Linux（第一次可能需要重新開機一次；會跳 UAC，請按「是」）'
    Say '  2. 在 Kali 建立使用者（要你自己輸入一組密碼）'
    Say '  3. 安裝精簡 CTF 工具、pwndbg、Claude Code，並建立解題工作區'
    if (-not $SkipVSCode) { Say '  4. 安裝 VS Code（winget 或官方安裝檔）' }
    Say '  5. 在桌面建立「CTF 解題啟動器」'
  }
  Say '注意：繼續執行代表你同意 winget 套件來源與上述軟體各自的授權條款。全程需要網路。' 'Yellow'
  $go = (Read-Host '開始嗎？(Y/N)') -match '^[Yy]'
  if (-not $go) { Say '已取消，沒有做任何變更。'; exit 0 }
}
Remove-ItemProperty -Path $RunOnceKey -Name 'CTFKitInstaller' -ErrorAction SilentlyContinue

if (-not (Copy-Package)) { Show-Summary '失敗' | Out-Null; exit 1 }
$PkgSrc = $PkgDir
if (-not (Invoke-Preflight -ForExtras:$ExtrasOnly)) { Say ''; Say '事前檢查有 [FAIL]，請先處理上面「需要你處理」的項目再重新執行。' 'Red'; exit 1 }

# ---------------- extras only
if ($ExtrasOnly) {
  if ((Get-Distros) -notcontains $DistroName) { Say "找不到 $DistroName。請先完成核心安裝（install.bat）。" 'Red'; exit 1 }
  $dockerOk = $false
  if (-not $NoDocker) { $dockerOk = Install-Docker } else { Note 'Docker Desktop' 'SKIP' '已指定不安裝' }
  Head 'Kali 選配工具（時間很長，可以放著；紀錄在 Kali 的 /var/log/ctf-install.log）'
  $pkgWsl = To-WslPath $PkgDir
  & wsl.exe -d $DistroName -u root -- bash "$pkgWsl/kali/setup-extras.sh" $KaliUser $WorkspaceName $pkgWsl $(if ($dockerOk) { '0' } else { '1' })
  $rc = $LASTEXITCODE
  Save-KaliLog 'kali-extras.log'
  Note 'Kali 選配工具' $(if ($rc -eq 0) { 'OK' } else { 'WARN' }) $(if ($rc -ne 0) { '有項目失敗（見上方 [FAIL] 與結果清單）；核心不受影響，可再執行一次補裝' })
  $nf = Show-Summary '選配層'
  exit $(if ($nf -gt 0) { 1 } else { 0 })
}

# ---------------- core
$stage = 'start'
if (-not (Enable-Wsl)) { Show-Summary '核心層' | Out-Null; exit 1 }
if (-not (Install-Distro)) { Show-Summary '核心層' | Out-Null; exit 1 }
if (-not (Setup-KaliUser)) { Show-Summary '核心層' | Out-Null; exit 1 }

Head 'Kali 核心工具（10–20 分鐘；紀錄在 Kali 的 /var/log/ctf-install.log）'
Say '請讓視窗保持開啟、電腦不要睡眠。進度會持續顯示。'
$pkgWsl = To-WslPath $PkgDir
& wsl.exe -d $DistroName -u root -- bash "$pkgWsl/kali/setup-core.sh" $KaliUser $WorkspaceName $pkgWsl $DistroName
$kaliRc = $LASTEXITCODE
Save-KaliLog 'kali-core.log'
Note 'Kali 核心工具' $(if ($kaliRc -eq 0) { 'OK' } else { 'FAIL' }) $(if ($kaliRc -ne 0) { '有步驟失敗，見上方 [FAIL] 行與 Kali 端結果清單；可再執行一次 install.bat 補裝' })

if (-not $SkipVSCode) { Install-VSCode } else { Note 'VS Code' 'SKIP' '已指定略過' }
Install-Launcher

if ($WithExtras) {
  Say ''; Say '接著安裝選配層…'
  $self = Join-Path $PkgDir 'install.ps1'
  $a = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $self, '-ExtrasOnly', '-Yes', '-KaliUser', $KaliUser, '-WorkspaceName', $WorkspaceName, '-DistroName', $DistroName)
  if ($NoDocker) { $a += '-NoDocker' }
  & powershell.exe @a
  Note '選配層' $(if ($LASTEXITCODE -eq 0) { 'OK' } else { 'WARN' }) '詳見上方輸出'
} else { Note '選配層' 'SKIP' '尚未安裝：核心完成後可雙擊 install-extras.bat，放著跑，不影響解題' }

$nf = Show-Summary '核心層'
Say ''
Say '接下來：' 'Cyan'
Say '  1. 如果這場比賽需要 VPN，先連上你自己的那一份（見操作手冊）。'
Say '  2. 雙擊桌面的「CTF 解題啟動器」：檢查環境、開啟 VS Code。'
Say '  3. 在 VS Code 的終端機輸入 claude，用你自己的 Claude 帳號登入（見操作手冊）。'
exit $(if ($nf -gt 0) { 1 } else { 0 })
