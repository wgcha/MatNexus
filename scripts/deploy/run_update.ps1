<#
압축을 푼 폴더에서 더블클릭으로 갱신한다 — `0_UPDATE_MatNexus.bat` 이 이것을 부른다(2026-12-30).

    1. 관리자 권한을 받는다.
    2. 설치 폴더를 MatNexus 서비스에서 찾는다 — 사람이 경로를 안 적는다.
    3. 설치된 버전 → 새 버전을 보여 주고 한 번 묻는다.
    4. deploy.ps1 -PackagePath <이 폴더> 를 돌린다. zip 은 필요 없다.
    5. 서버가 새 버전으로 답하는지 보고 결과를 알린다. 창은 사람이 닫는다.

**같은 버전이나 옛 버전이면 기본 단추가 「아니오」 다.** 배포는 직전 폴더(_prev)를 덮으므로, 실수로
한 번 더 누르면 되돌릴 버전이 방금 깐 것으로 바뀐다. 동시에 둘이 도는 것도 막는다.

처음 설치(서비스 없음)는 DB 비밀번호 같은 것을 물어야 해서 여기서 안 한다 — install.ps1.

한글은 대화 상자에만 쓴다. 콘솔에서는 글꼴 · 코드 페이지에 따라 깨진 적이 있다(pilot.ps1).
#>

param(
    # 묻지도 기다리지도 않는다 — 자동 시험용.
    [switch]$Yes
)

$ErrorActionPreference = 'Stop'
$title = 'MatNexus 업데이트'

# 콘솔 뒤에 숨지 않게 맨 위 창을 주인으로 둔다. 돌려주는 값은 눌린 단추('Yes' · 'No' · 'OK').
function Show-Box([string]$text, [string]$buttons, [string]$icon, [string]$default = 'Button1') {
    if ($Yes) { Write-Host "[dialog] $icon"; return 'Yes' }
    Add-Type -AssemblyName System.Windows.Forms
    $owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true }
    try {
        return [string][System.Windows.Forms.MessageBox]::Show($owner, $text, $title, $buttons, $icon, $default)
    } finally { $owner.Dispose() }
}

function Stop-Update([string]$text) {
    [void](Show-Box $text 'OK' 'Warning')
    exit 1
}

function Read-Version([string]$folder) {
    $line = Get-Content -LiteralPath (Join-Path $folder 'BUILD_INFO.txt') -ErrorAction SilentlyContinue |
        Where-Object { $_ -match '^version=' } | Select-Object -First 1
    if ($line) { return ($line -replace '^version=', '').Trim() }
    return ''
}

function ConvertTo-Version([string]$text) {
    $parsed = $null
    if ([version]::TryParse($text.TrimStart('v'), [ref]$parsed)) { return $parsed }
    return $null
}

# 관리자로 다시 뜨면 네트워크 드라이브가 안 보여 창이 말없이 닫힌다 — 그 전에 말한다.
$root = [System.IO.Path]::GetPathRoot($PSScriptRoot)
if ($root.StartsWith('\\') -or (New-Object System.IO.DriveInfo $root).DriveType -eq 'Network') {
    Stop-Update "네트워크 폴더에서는 실행할 수 없습니다.`n서버의 로컬 디스크(예: C:\Temp)에 압축을 풀고 다시 실행해 주세요."
}

$me = New-Object Security.Principal.WindowsPrincipal ([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    try {
        Start-Process powershell -Verb RunAs -ArgumentList "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`""
    } catch {
        Stop-Update "관리자 권한이 있어야 업데이트할 수 있습니다.`n아무것도 바뀌지 않았습니다. 다시 실행하고 「예」를 눌러 주세요."
    }
    exit 0
}

$created = $false
$mutex = New-Object System.Threading.Mutex($true, 'Global\MatNexusUpdate', [ref]$created)
if (-not $created) { Stop-Update '업데이트가 이미 실행 중입니다. 열려 있는 창이 끝날 때까지 기다려 주세요.' }

$service = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\MatNexus\Parameters' -ErrorAction SilentlyContinue
if (-not $service -or -not $service.AppDirectory) {
    Stop-Update "이 컴퓨터에서 설치된 MatNexus 서비스를 찾지 못했습니다.`n아무것도 바뀌지 않았습니다. 처음 설치하는 서버라면 배포.md 의 「초기 배포」 를 따라 주세요."
}
$appPath = Split-Path -Parent $service.AppDirectory

$new = Read-Version $PSScriptRoot
$current = Read-Version $appPath
$shown = if ($current) { $current } else { '알 수 없음' }
$body = "설치 폴더: $appPath`n설치된 버전: $shown`n새 버전: $new`n`n"
$newer = ConvertTo-Version $new
$older = ConvertTo-Version $current
if ($newer -and $older -and $newer -le $older) {
    $body += "이미 같은 버전이거나 더 새 버전이 설치되어 있습니다.`n다시 설치하면 되돌리기용으로 보관한 이전 버전이 지워집니다.`n`n그래도 설치할까요?"
    $answer = Show-Box $body 'YesNo' 'Warning' 'Button2'
} else {
    $body += "몇 분간 접속이 끊깁니다. 지금 업데이트할까요?"
    $answer = Show-Box $body 'YesNo' 'Question'
}
if ($answer -ne 'Yes') { exit 0 }

Write-Host "MatNexus update: $current -> $new ($appPath)"
Write-Host 'Do not close this window until it is finished.'
Write-Host ''

# 따로 띄운다 — deploy.ps1 이 어떻게 끝나든(throw · exit) 여기로 돌아와 결과를 알린다.
$ErrorActionPreference = 'Continue'
& powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'deploy.ps1') -AppPath $appPath -PackagePath $PSScriptRoot
$code = $LASTEXITCODE
$ErrorActionPreference = 'Stop'

# deploy.ps1 은 서버가 답하지 않아도 0 으로 끝난다(경고만 낸다). 성공이라고 말하기 전에 직접 본다.
$answering = ''
if ($code -eq 0) {
    $port = 8010
    $line = Select-String -LiteralPath (Join-Path $appPath 'backend\.env') -Pattern '^\s*PORT\s*=\s*(\d+)' -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($line) { $port = [int]$line.Matches[0].Groups[1].Value }
    try { $answering = (Invoke-RestMethod -UseBasicParsing "http://127.0.0.1:$port/api/health" -TimeoutSec 15).version } catch { }
}

Write-Host ''
if ($code -ne 0) {
    Write-Host "UPDATE FAILED (exit $code). Do not run it again. Keep this window and send a screenshot." -ForegroundColor Red
    [void](Show-Box "업데이트가 끝나지 않았습니다.`n`n다시 실행하지 말고, 뒤에 있는 검은 창의 내용을 캡처해서 보내 주세요." 'OK' 'Error')
} elseif ($answering -ne $new) {
    $code = 2
    Write-Host "Files were updated, but the server does not answer as $new. Send a screenshot of this window." -ForegroundColor Yellow
    [void](Show-Box "파일은 $new 로 바뀌었지만 서버가 새 버전으로 응답하지 않습니다.`n`n다시 실행하지 말고, 뒤에 있는 검은 창의 내용을 캡처해서 보내 주세요." 'OK' 'Warning')
} else {
    Write-Host "UPDATE COMPLETE: $new" -ForegroundColor Green
    [void](Show-Box "$new 업데이트가 끝났습니다.`n`n브라우저에서 Ctrl+F5 를 누르고 왼쪽 위 버전을 확인해 주세요." 'OK' 'Information')
}
if (-not $Yes) { [void](Read-Host 'Press Enter to close') }
exit $code
