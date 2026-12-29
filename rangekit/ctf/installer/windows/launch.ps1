# CTF 解題啟動器（Windows 端）：（選用）檢查網路 → 啟動 WSL 與環境檢查 → 開啟 VS Code（或終端機）
# 桌面捷徑會呼叫它。-PlatformUrl <網址> 才會對該網址送一個 HEAD 請求確認 VPN／網路；不給就不檢查。-NoCode 不開 VS Code（改開 Kali 終端機）
param(
  [string]$Distro = 'kali-linux',
  [string]$Workspace = 'workspace',
  [string]$PlatformUrl = '',
  [switch]$SkipVpnCheck,
  [switch]$NoCode
)
$ErrorActionPreference = 'Continue'
$env:WSL_UTF8 = '1'
try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch { Write-Verbose $_.Exception.Message }
Set-Location $env:SystemDrive\
function Say($m, $c = 'Gray') { Write-Host $m -ForegroundColor $c }
function Done($code) { Say ''; Read-Host '按 Enter 關閉視窗' | Out-Null; exit $code }

Say '=== CTF 解題啟動器 ===' 'Cyan'

# 1. VPN：只對平台首頁送「一個」HEAD 請求，確認 VPN 通了（不登入、不讀內容、不重試、不掃描）
if ($PlatformUrl -and -not $SkipVpnCheck) {
  try {
    $r = Invoke-WebRequest -Uri $PlatformUrl -Method Head -UseBasicParsing -TimeoutSec 10 -ErrorAction Stop
    Say "[ OK ] VPN：連得到平台（HTTP $([int]$r.StatusCode)）" 'Green'
  } catch {
    if ($_.Exception.Response) { Say "[ OK ] VPN：連得到平台（HTTP $([int]$_.Exception.Response.StatusCode)）" 'Green' }
    else {
      Say '[WARN] 連不到平台。請確認：' 'Yellow'
      Say '       1) 比賽需要的 VPN 已連上（用你自己的設定檔，不要共用）' 'Yellow'
      Say '       2) 比賽已經開始，之前平台可能還沒開放' 'Yellow'
      Say '       3) 網路本身是通的（開瀏覽器試別的網站）' 'Yellow'
      Say "       技術細節：$($_.Exception.Message)" 'DarkGray'
      $a = Read-Host '仍要繼續啟動環境嗎？(Y/N)'
      if ($a -notmatch '^[Yy]') { Done 1 }
    }
  }
} else { Say '[SKIP] VPN／平台檢查（未指定 -PlatformUrl 或已略過）' 'DarkGray' }

# 2. WSL / 發行版
if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) { Say '[FAIL] 這台電腦沒有 WSL。請先雙擊 install.bat 安裝。' 'Red'; Done 1 }
$distros = @((& wsl.exe -l -q 2>$null) | ForEach-Object { ("$_" -replace "`0", '').Trim() } | Where-Object { $_ })
if ($distros -notcontains $Distro) { Say "[FAIL] 找不到 $Distro。請先雙擊 install.bat 安裝。" 'Red'; Done 1 }
# 非登入 shell + 標記行：Kali 的登入 shell 在有終端機時會印歡迎訊息（kali-motd），不能拿「第一行」當路徑
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$probe = 'touch "$HOME/.hushlogin" 2>/dev/null; W="$HOME/ctf/' + $Workspace + '"; echo "CTFKIT_WS=$W"; if [ -f "$W/up.sh" ]; then echo CTFKIT_OK=yes; else echo CTFKIT_OK=no; fi'
$raw = @(& wsl.exe -d $Distro --exec bash -c $probe 2>$null | ForEach-Object { ("$_" -replace "`0", '').Trim() })
$ws = ($raw | Where-Object { $_ -match '^CTFKIT_WS=' } | Select-Object -Last 1) -replace '^CTFKIT_WS=', ''
$hasWs = ($raw | Where-Object { $_ -match '^CTFKIT_OK=' } | Select-Object -Last 1) -replace '^CTFKIT_OK=', ''
if (-not $ws) {
  Say '[FAIL] 讀不到 Kali 回應（不代表工作區不存在）。實際回傳：' 'Red'
  $raw | Select-Object -First 8 | ForEach-Object { Say "  $_" 'DarkGray' }
  Say '請先開 Kali 終端機看有沒有錯誤，或把這段畫面貼到隊伍頻道。' 'Yellow'
  Done 1
}
if ($hasWs -ne 'yes') { Say "[FAIL] 找不到 $ws/up.sh。請開 Kali 終端機輸入 ls ~/ctf/$Workspace 確認；真的沒有才需要重新雙擊 install.bat。" 'Red'; Done 1 }
Say "[ OK ] 工作區：$ws" 'Green'

# 3. 啟動 + 環境檢查（輸出直接顯示；核心 [FAIL] 才需要處理，[SKIP] 是選配）
Say ''
& wsl.exe -d $Distro -- bash -lc "cd $ws && ./up.sh"
$rc = $LASTEXITCODE
if ($rc -ne 0) { Say '[WARN] 環境檢查有核心項目失敗。可以先看上面的 [FAIL]；重跑 install.bat 通常能補好。' 'Yellow' }

# 4. 開工作區：VS Code（Remote-WSL）優先，沒有就開 Kali 終端機
$code = @((Join-Path $env:LOCALAPPDATA 'Programs\Microsoft VS Code\bin\code.cmd'), (Join-Path $env:ProgramFiles 'Microsoft VS Code\bin\code.cmd')) | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($code -and -not $NoCode) {
  Say ''
  Say '開啟 VS Code…（第一次會下載 VS Code Server，請等一下）' 'Cyan'
  Start-Process -FilePath $code -ArgumentList @('--remote', "wsl+$Distro", $ws) -WindowStyle Hidden
  Say '到 VS Code 的終端機（Ctrl+`）輸入 claude 開始。第一次要登入你的 Claude 帳號。' 'Green'
  Say "（慣用 Claude 桌面版的話：Code 分頁選 $Distro 這個環境，資料夾選 \\wsl.localhost\$Distro\home\你的帳號\ctf\$Workspace ，細節見手冊。）" 'DarkGray'
} else {
  Say ''
  Say '開啟 Kali 終端機（在裡面輸入 claude 開始）…' 'Cyan'
  Start-Process -FilePath 'wsl.exe' -ArgumentList @('-d', $Distro, '--cd', $ws)
}
Start-Sleep -Seconds 3
Done 0
