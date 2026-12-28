<#
간이 운영 — 운영판이 도는 서버에 **따로 한 벌**을 다른 포트로 띄운다.

    .\pilot.ps1                      # 설치. 새 패키지로 다시 부르면 갱신(간이판에 쌓인 자료는 그대로)
    .\pilot.ps1 -Action Status
    .\pilot.ps1 -Action Refresh -Force   # 운영 자료를 다시 떠 온다 — 간이판에 쌓인 것은 사라진다
    .\pilot.ps1 -Action Uninstall

## 왜 install.ps1 을 폴더 · 포트만 바꿔 쓰지 않나 (2026-12-28)

서비스 이름(`MatNexus` · `MatNexusWorker` · `MatNexusMcp`)과 감시 작업 이름이 **고정**이라, 다른
`-AppPath` 로 부르면 새 서비스가 생기는 것이 아니라 **운영 서비스가 새 폴더를 가리키게 바뀐다**
(service.ps1 의 「이미 있음 — 설정만 다시 맞춥니다」). `-NoService` 로 넣어도 다음 `deploy.ps1` 이
운영 서비스를 멈추고 감시를 간이판으로 돌려놓는다. 그래서 그 스크립트들을 부르지 않는다.

## 운영판에서 하는 일은 읽기뿐이다

`backend\.env` 를 읽고, `pg_dump` 로 DB 를 뜨고, 파일스토어를 복사한다. 나머지는 전부 제 것이다:

    <AppPath> · _venvs · _data · _tools       폴더
    <DbName>                                  같은 PostgreSQL 안의 다른 DB
    MatNexusPilot · MatNexusPilotWorker       서비스
    REFRESH_COOKIE_NAME=mnx_refresh_pilot     브라우저 쿠키는 **포트를 가리지 않는다** — 이름이
                                              같으면 한쪽에 로그인할 때 다른 쪽 세션이 풀린다
    JWT_SECRET                                새로 만든다. 운영의 토큰이 여기서 안 통하고, 봉인된 외부
                                              연결 토큰(secretbox)도 안 풀려 바깥 시스템을 안 부른다

MCP 와 감시 작업은 두지 않는다. 관리자 PowerShell 에서 실행한다.
#>

param(
    [ValidateSet('Install', 'Refresh', 'Status', 'Uninstall')]
    [string]$Action = 'Install',
    # 운영판 폴더. 비우면 MatNexus 서비스에서 찾고, 없으면 C:\Server\MatNexus.
    [string]$SourcePath,
    # 비우면 깔려 있는 간이판을 서비스에서 찾고, 처음이면 드라이브를 물어 <드라이브>:\Server\MNX-UI 에 둔다.
    [string]$AppPath,
    # 비우면 처음 설치할 때 묻는다. 이미 깔린 간이판은 그 포트를 그대로 쓴다.
    [int]$Port,
    # 비우면 깔려 있는 간이판의 것. 처음이면 matnexus_pilot(있으면 matnexus_pilot2 …).
    [string]$DbName,
    # 비우면 이 스크립트 옆의 deploy_package.zip.
    [string]$ZipPath,
    # python 3.13 · PostgreSQL bin 폴더를 저절로 못 찾을 때.
    [string]$PythonExe,
    [string]$PgBin,
    # Refresh 는 간이판 DB 를 지우고 다시 만든다 — 알고 부른다는 표시.
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

foreach ($pair in @(@('SourcePath', $SourcePath), @('AppPath', $AppPath), @('DbName', $DbName),
        @('ZipPath', $ZipPath), @('PythonExe', $PythonExe), @('PgBin', $PgBin))) {
    if ($pair[1] -and $pair[1].StartsWith('-')) {
        throw "-$($pair[0]) 값이 '$($pair[1])' 입니다 — 매개변수의 대시는 하나입니다. 아무것도 실행하지 않았습니다."
    }
}

function Write-Log([string]$m) { Write-Host "[$(Get-Date -Format 'HH:mm:ss')] $m" }

# 5.1 은 네이티브 명령의 stderr 한 줄을 종료성 오류로 바꾼다 — 종료 코드로만 판정한다.
function Invoke-Native {
    param([Parameter(Mandatory = $true)][string]$What, [Parameter(Mandatory = $true)][scriptblock]$Command, [int]$MaxOk = 0)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Command; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $previous }
    if ($code -gt $MaxOk -or $code -lt 0) { throw "$What 실패 (exit $code)" }
}

function Read-EnvValue([string]$file, [string]$name) {
    $line = Get-Content $file -Encoding UTF8 | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -Last 1
    if (-not $line) { return $null }
    return ($line -replace "^\s*$name\s*=", '').Trim().Trim([char]34).Trim([char]39)
}

# 쓰는 중인 포트인가. **바인딩만 해 보면 모자란다** — 다른 앱이 127.0.0.1 이나 IPv6 에만 붙어 있으면
# 전역 바인딩이 성공한다. 듣고 있는 목록을 먼저 본다.
function Test-PortFree([int]$at) {
    $listening = [Net.NetworkInformation.IPGlobalProperties]::GetIPGlobalProperties().GetActiveTcpListeners()
    if ($listening | Where-Object { $_.Port -eq $at }) { return $false }
    $listener = New-Object Net.Sockets.TcpListener ([Net.IPAddress]::Any, $at)
    try { $listener.Start(); return $true } catch { return $false } finally { $listener.Stop() }
}

function Test-Health([int]$at) {
    try { return Invoke-RestMethod -UseBasicParsing -Uri "http://127.0.0.1:$at/api/health" -TimeoutSec 5 } catch { return $null }
}

# 묻고, 못 쓰는 답이면 까닭을 말하고 다시 묻는다. $Problem 은 까닭(쓸 수 있으면 빈 값)을 낸다.
function Read-Choice([string]$Question, [string]$Default, [scriptblock]$Problem) {
    for ($try = 0; $try -lt 10; $try++) {
        # 물을 수 없는 자리(-NonInteractive)에서는 Read-Host 가 오류를 낸다 — 기본값으로 간다.
        try { $answer = "$(Read-Host "$Question (그냥 Enter 를 누르면 $Default)")".Trim() } catch { $answer = '' }
        if (-not $answer) { $answer = $Default }
        $why = & $Problem $answer
        if (-not $why) { return $answer }
        Write-Host "  $why 다시 넣어 주세요." -ForegroundColor Yellow
    }
    throw '쓸 수 있는 답을 받지 못했습니다. 아무것도 바뀌지 않았습니다.'
}

# 서비스가 가리키는 앱 폴더. 등록돼 있지 않으면 $null.
function Get-ServiceAppPath([string]$name) {
    $found = Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$name\Parameters" -ErrorAction SilentlyContinue
    if ($found -and $found.AppDirectory) { return (Split-Path -Parent $found.AppDirectory) }
    return $null
}

if (-not $SourcePath) { $SourcePath = Get-ServiceAppPath 'MatNexus' }
if (-not $SourcePath) { $SourcePath = 'C:\Server\MatNexus' }
$SourcePath = $SourcePath.TrimEnd('\')

$installed = Get-ServiceAppPath 'MatNexusPilot'
$AppPath = $AppPath.TrimEnd('\')
if ($installed -and $AppPath -and $AppPath -ne $installed) {
    throw "간이판은 $installed 에 있습니다. -AppPath 를 빼고 부르세요. 다른 곳으로 옮기려면 먼저 -Action Uninstall 을 하세요."
}
if (-not $AppPath) { $AppPath = $installed }
if (-not $AppPath -and $Action -ne 'Install') { Write-Host '간이판이 설치돼 있지 않습니다.'; exit 0 }

function Get-SourceStore {
    $path = Read-EnvValue $sourceEnv 'FILESTORE_DIR'
    if (-not $path) { $path = 'filestore' }
    if (-not [IO.Path]::IsPathRooted($path)) { $path = Join-Path (Join-Path $SourcePath 'backend') $path }
    return $path
}
$sourceEnv = Join-Path $SourcePath 'backend\.env'

# --- 드라이브 — 처음 설치할 때 묻는다 ------------------------------------------------
if (-not $AppPath) {
    if (-not (Test-Path $sourceEnv)) { throw "운영판을 찾지 못했습니다: $sourceEnv — -SourcePath 로 운영판 폴더를 지정하세요." }
    $drives = @([IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Fixed' -and $_.IsReady })
    $storeBytes = 0
    if (Test-Path (Get-SourceStore)) {
        $storeBytes = (Get-ChildItem (Get-SourceStore) -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    }
    $needGb = [math]::Round($storeBytes / 1GB + 5, 1)
    Write-Host "설치할 드라이브 — 프로그램과 첨부 사본이 들어갑니다(약 ${needGb}GB). DB 는 PostgreSQL 이 쓰는 드라이브에 남습니다."
    foreach ($one in $drives) {
        Write-Host ("  {0}  여유 {1:N1}GB / 전체 {2:N1}GB" -f $one.Name.Substring(0, 2), ($one.AvailableFreeSpace / 1GB), ($one.TotalSize / 1GB))
    }
    $letter = Read-Choice '드라이브' ($SourcePath.Substring(0, 1).ToUpper()) {
        param($answer)
        $picked = $drives | Where-Object { $answer -match '^[A-Za-z]:?\\?$' -and $_.Name[0] -eq $answer.ToUpper()[0] }
        if (-not $picked) { "'$answer' 은(는) 위 목록에 없는 드라이브입니다." }
        elseif ($picked.AvailableFreeSpace / 1GB -lt $needGb) { "$answer 드라이브는 여유가 모자랍니다." }
    }
    $AppPath = $letter.Substring(0, 1).ToUpper() + ':\Server\MNX-UI'
    Write-Log "설치 위치: $AppPath"
}
$dataPath = $AppPath + '_data'
$envFile = Join-Path $AppPath 'backend\.env'
$python = Join-Path ($AppPath + '_venvs') 'backend\Scripts\python.exe'
$nssm = Join-Path ($AppPath + '_tools') 'nssm.exe'

# 이 폴더가 간이판의 것인가(쿠키 이름이 표식이다). 그러면 DB 이름도 거기 적힌 것을 쓴다.
$marked = (Test-Path $envFile) -and ((Read-EnvValue $envFile 'REFRESH_COOKIE_NAME') -eq 'mnx_refresh_pilot')
$installedDb = if ($marked -and (Read-EnvValue $envFile 'DATABASE_URL') -match '://[^/]+/([^?]+)') { $Matches[1] } else { '' }
$autoDb = -not $DbName -and -not $installedDb
if (-not $DbName) { $DbName = if ($installedDb) { $installedDb } else { 'matnexus_pilot' } }
$services = @(
    @{ Name = 'MatNexusPilot'; Script = 'run.py'; Log = 'service-server.log' },
    @{ Name = 'MatNexusPilotWorker'; Script = 'run_worker.py'; Log = 'service-worker.log' }
)

function Show-Status {
    foreach ($svc in $services) {
        $found = Get-Service $svc.Name -ErrorAction SilentlyContinue
        Write-Host ("  {0,-20} {1}" -f $svc.Name, $(if ($found) { $found.Status } else { '등록 안 됨' }))
    }
    if (-not (Test-Path $envFile)) { Write-Host "  간이판이 설치돼 있지 않습니다: $AppPath"; return }
    $at = [int](Read-EnvValue $envFile 'PORT')
    $health = Test-Health $at
    Write-Host "  간이판 :$at  $(if ($health) { "답합니다 — $($health.version), DB $($health.database)" } else { '답이 없습니다' })"
    Write-Host "  로그   $dataPath\logs"
}

function Stop-Pilot {
    foreach ($name in @('MatNexusPilotWorker', 'MatNexusPilot')) {
        $found = Get-Service $name -ErrorAction SilentlyContinue
        if ($found -and $found.Status -ne 'Stopped') { Stop-Service $name -Force; Write-Log "$name 멈춤" }
    }
}

if ($Action -eq 'Status') { Show-Status; exit 0 }

# --- 시작 전 확인 — 여기서 걸리면 아무것도 바뀌지 않는다 ------------------------------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw '관리자 PowerShell 에서 실행하세요.'
}
# 접두가 같으면 운영의 _data · _venvs · _prev 와 겹칠 수 있고, deploy.ps1 의 「폴더를 잡고 있는 것」
# 찾기도 두 벌을 못 가른다.
if ($AppPath.StartsWith($SourcePath, [StringComparison]::OrdinalIgnoreCase) -or
    $SourcePath.StartsWith($AppPath, [StringComparison]::OrdinalIgnoreCase)) {
    throw "-AppPath($AppPath)가 운영판 폴더($SourcePath)와 겹칩니다. 'C:\Server\MNX-UI' 처럼 앞부분이 다른 이름을 쓰세요."
}

if ($Action -eq 'Uninstall') {
    Stop-Pilot
    foreach ($svc in $services) {
        if (Get-Service $svc.Name -ErrorAction SilentlyContinue) {
            Invoke-Native "$($svc.Name) 제거" { & $nssm remove $svc.Name confirm }
        }
    }
    Get-NetFirewallRule -DisplayName 'MatNexus Pilot *' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Write-Host ''
    Write-Host '간이판의 서비스와 방화벽 규칙을 뺐습니다. 자료는 남겨 두었습니다 — 필요 없으면 손으로 지우세요:'
    Write-Host "  폴더 : $AppPath · ${AppPath}_venvs · ${AppPath}_data · ${AppPath}_tools"
    Write-Host "  DB   : $DbName"
    exit 0
}

if (-not (Test-Path $sourceEnv)) { throw "운영판을 찾지 못했습니다: $sourceEnv — -SourcePath 로 운영판 폴더를 지정하세요." }
if ($DbName -cnotmatch '^[a-z][a-z0-9_]{0,50}$') { throw "-DbName 은 영문 소문자 · 숫자 · 밑줄만 씁니다: $DbName" }

# 환경변수는 .env 를 이긴다 — 서버 전체에 걸려 있으면 간이판이 운영 DB 를 볼 수 있다.
foreach ($name in @('DATABASE_URL', 'PORT', 'HOST', 'FILESTORE_DIR', 'LOG_DIR', 'JWT_SECRET', 'APP_ENV', 'REFRESH_COOKIE_NAME')) {
    if ([Environment]::GetEnvironmentVariable($name, 'Machine')) {
        throw "시스템 환경변수 $name 이 걸려 있어 간이판이 운영 설정을 따라갈 수 있습니다. 그것을 옮긴 뒤 다시 하세요."
    }
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue   # 이 창에만 걸린 것
}

$sourceDsn = Read-EnvValue $sourceEnv 'DATABASE_URL'
if ($sourceDsn -notmatch '://(?<user>[^:]+):(?<pw>[^@]*)@(?<host>[^:/]+):(?<port>\d+)/(?<db>[^?]+)') {
    throw "운영판의 DATABASE_URL 을 읽지 못했습니다: $sourceEnv"
}
$dbUser = [uri]::UnescapeDataString($Matches['user']); $dbPassword = [uri]::UnescapeDataString($Matches['pw'])
$dbHost = $Matches['host']; $dbPort = $Matches['port']; $sourceDb = $Matches['db']
if ($DbName -eq $sourceDb) { throw "-DbName 이 운영 DB($sourceDb)와 같습니다." }

$sourcePort = Read-EnvValue $sourceEnv 'PORT'
if (-not $sourcePort) { $sourcePort = 8010 }
$sourceMcpPort = Read-EnvValue $sourceEnv 'MCP_PORT'
if (-not $sourceMcpPort) { $sourceMcpPort = 8012 }

# 못 쓰는 까닭. 쓸 수 있으면 빈 값이다. 운영판의 것은 **지금 멈춰 있어도** 비켜 간다.
function Get-PortProblem([string]$answer) {
    $at = 0
    [void][int]::TryParse($answer, [ref]$at)
    if ($at -lt 1024 -or $at -gt 65535) { return '포트는 1024 ~ 65535 사이의 숫자입니다.' }
    if ($at -eq [int]$sourcePort) { return "$at 은(는) 운영판의 포트입니다." }
    if ($at -eq [int]$sourceMcpPort) { return "$at 은(는) 운영판의 AI 연결(MCP) 포트입니다." }
    if (-not (Test-PortFree $at)) { return "포트 $at 을(를) 이미 쓰고 있습니다." }
    return ''
}

$sourceStore = Get-SourceStore
$store = Join-Path $dataPath 'filestore'

# 이 폴더 · DB 가 간이판의 것인가. 아니면 손대지 않는다.
$ours = $marked -and $installedDb -eq $DbName
if ((Test-Path $AppPath) -and -not $ours) {
    throw "$AppPath 가 이미 있는데 이 설정(DB $DbName)의 간이판이 아닙니다. 다른 -AppPath 를 주거나 처음에 준 -DbName 을 그대로 주세요."
}

# --- 포트 — 처음 설치할 때 묻는다 ---------------------------------------------------
if ($ours) {
    $kept = [int](Read-EnvValue $envFile 'PORT')
    if ($PSBoundParameters.ContainsKey('Port') -and $Port -ne $kept) {
        Write-Warning "이미 깔린 간이판의 포트 $kept 을(를) 그대로 씁니다(-Port $Port 는 처음 설치할 때만 씁니다)."
    }
    $Port = $kept
} else {
    $free = 8020
    while ($free -lt 8120 -and (Get-PortProblem "$free")) { $free++ }
    if ($PSBoundParameters.ContainsKey('Port')) {
        $problem = Get-PortProblem "$Port"
        if ($problem) { throw "$problem 비어 있는 번호: $free" }
    } else {
        $Port = [int](Read-Choice '간이판 포트 번호' "$free" ${function:Get-PortProblem})
    }
    Write-Log "포트 $Port : 비어 있음 — 진행합니다."
}

# --- PostgreSQL 도구 — 서버와 같은 판을 쓴다 --------------------------------------
$bins = @()
if ($PgBin) { $bins += $PgBin } else {
    $bins += @(Get-CimInstance Win32_Service -Filter "Name LIKE 'postgresql%'" | ForEach-Object {
            if ($_.PathName -match '^"?(.+?)\\pg_ctl') { $Matches[1] } })
    $bins += @(Get-ChildItem 'C:\Program Files\PostgreSQL\*\bin' -Directory -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
}
$bins = @($bins | Where-Object { Test-Path (Join-Path $_ 'psql.exe') } | Select-Object -Unique)
if (-not $bins) { throw 'PostgreSQL 의 bin 폴더를 찾지 못했습니다. -PgBin 으로 지정하세요.' }
$script:pg = $bins[0]
$env:PGPASSWORD = $dbPassword
$env:PGCLIENTENCODING = 'UTF8'
$connect = @('-h', $dbHost, '-p', $dbPort, '-U', $dbUser)

function Invoke-Sql([string]$db, [string]$sql) {
    $out = Invoke-Native "psql($db)" { & (Join-Path $script:pg 'psql.exe') @connect -d $db -v ON_ERROR_STOP=1 -tAc $sql }
    return ($out -join "`n").Trim()
}

function Copy-ProductionData {
    # 옆 이름으로 다 만든 뒤에 바꾼다 — 도중에 실패해도 쓰던 간이판은 그대로다.
    $made = $DbName + '_new'
    $dump = Join-Path $dataPath 'production.dump'
    New-Item -ItemType Directory -Force -Path $dataPath, $store | Out-Null
    try {
        Write-Log "운영 DB 뜨기(읽기만): $sourceDb"
        Invoke-Native 'pg_dump' { & (Join-Path $script:pg 'pg_dump.exe') @connect -Fc -f $dump $sourceDb }
        Write-Log "간이판 DB 만들기: $DbName"
        Invoke-Sql 'postgres' "drop database if exists $made" | Out-Null
        Invoke-Sql 'postgres' "create database $made template template0 encoding 'UTF8'" | Out-Null
        Invoke-Native 'pg_restore' { & (Join-Path $script:pg 'pg_restore.exe') @connect --no-owner --no-privileges -d $made $dump }
    } finally {
        Remove-Item -Force $dump -ErrorAction SilentlyContinue
    }
    if (Test-Path $sourceStore) {
        Write-Log "파일스토어 복사(읽기만): $sourceStore -> $store"
        # robocopy 는 0~7 이 성공이다. /MIR 를 쓰지 않는다 — 지우는 일이 없게.
        Invoke-Native 'robocopy' { robocopy.exe $sourceStore $store /E /R:2 /W:5 /NFL /NDL /NJH /NP } -MaxOk 7 | Out-Null
    }
    Stop-Pilot
    Invoke-Sql 'postgres' "select pg_terminate_backend(pid) from pg_stat_activity where datname = '$DbName'" | Out-Null
    Invoke-Sql 'postgres' "drop database if exists $DbName" | Out-Null
    Invoke-Sql 'postgres' "alter database $made rename to $DbName" | Out-Null
}

$staging = $AppPath + '_staging'
$sourceWasUp = [bool](Test-Health ([int]$sourcePort))
try {
    $major = Invoke-Sql 'postgres' "select current_setting('server_version_num')::int / 10000"
    $same = $bins | Where-Object { ((& (Join-Path $_ 'pg_dump.exe') --version) -join '') -match "\) $major\." } | Select-Object -First 1
    if ($same) { $script:pg = $same } else { throw "PostgreSQL $major 의 도구를 찾지 못했습니다. -PgBin 으로 그 판의 bin 폴더를 지정하세요." }
    Write-Log "PostgreSQL $major · 도구 $script:pg"

    $haveDb = (Invoke-Sql 'postgres' "select 1 from pg_database where datname = '$DbName'") -eq '1'
    # 제거하고 다시 깔면 옛 DB 가 남아 있다 — 덮지 않고 다음 이름으로 간다.
    for ($n = 2; $haveDb -and $autoDb; $n++) {
        Write-Log "DB $DbName 이 이미 있어 그대로 둡니다 — 다른 이름을 씁니다."
        $DbName = "matnexus_pilot$n"
        $haveDb = (Invoke-Sql 'postgres' "select 1 from pg_database where datname = '$DbName'") -eq '1'
    }
    if ($haveDb -and -not $ours) { throw "DB $DbName 이 이미 있습니다. 덮지 않습니다 — 다른 -DbName 을 주세요." }
    if ($Action -eq 'Refresh') {
        if (-not $ours) { throw '간이판이 아직 없습니다. 먼저 설치하세요.' }
        if (-not $Force) { throw "간이판에 쌓인 자료(요청 · 만든 카드)가 사라지고 운영 자료로 바뀝니다. 알고 하는 것이면 -Force 를 붙이세요." }
    }

    # 자리가 모자라면 PostgreSQL 이 쓰는 드라이브까지 채워 **운영판이 멈춘다** — 먼저 잰다.
    if ($Action -eq 'Refresh' -or -not $haveDb) {
        $files = 0
        if (Test-Path $sourceStore) { $files = (Get-ChildItem $sourceStore -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum }
        $dbBytes = [long](Invoke-Sql 'postgres' "select pg_database_size('$sourceDb')")
        $need = [math]::Round(($files + 2 * $dbBytes) / 1GB + 5, 1)
        $drives = @((Split-Path -Qualifier $AppPath))
        if ($dbHost -in @('localhost', '127.0.0.1', '::1', $env:COMPUTERNAME)) {
            $drives += (Invoke-Sql 'postgres' 'show data_directory').Substring(0, 2)
        }
        foreach ($drive in ($drives | Select-Object -Unique)) {
            $free = [math]::Round((Get-PSDrive $drive.TrimEnd(':')).Free / 1GB, 1)
            if ($free -lt $need) { throw "$drive 여유 ${free}GB — 운영 자료 사본까지 ${need}GB 가 필요합니다." }
            Write-Log "$drive 여유 ${free}GB (필요 ${need}GB)"
        }
    }

    # --- 코드 ----------------------------------------------------------------
    if ($Action -eq 'Install') {
        if (-not $ZipPath) { $ZipPath = Join-Path $PSScriptRoot 'deploy_package.zip' }
        if (-not (Test-Path $ZipPath)) { throw "패키지를 찾을 수 없습니다: $ZipPath" }
        if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
        Write-Log "펼치기: $staging"
        Expand-Archive -Path $ZipPath -DestinationPath $staging -Force
        foreach ($must in @('backend\run.py', 'backend\packages', 'frontend\dist\index.html', 'venv_sync.ps1', 'bin\nssm.exe')) {
            if (-not (Test-Path (Join-Path $staging $must))) { throw "패키지에 $must 이(가) 없습니다." }
        }
        # 운영 DB 가 이 코드보다 새 판이면 사본에 마이그레이션을 못 건다 — 복사하기 전에 안다.
        $at = Invoke-Sql $(if ($haveDb) { $DbName } else { $sourceDb }) 'select version_num from alembic_version'
        $known = Get-ChildItem (Join-Path $staging 'backend\migrations\versions') -Filter '*.py' |
            Select-String -Pattern "^revision\b.*[`"']$at[`"']" -List
        if (-not $known) {
            throw "운영판이 이 패키지보다 새 버전입니다(DB $at). 신규 UI 를 그 버전에 맞춘 새 패키지가 필요합니다."
        }
        # MCP 는 두지 않는다 — 폴더째 빼면 venv_sync 도 건너뛴다.
        Remove-Item -Recurse -Force (Join-Path $staging 'mcp_server') -ErrorAction SilentlyContinue

        $stagedEnv = Join-Path $staging 'backend\.env'
        if ($ours) {
            Copy-Item $envFile $stagedEnv
        } else {
            $pilotDsn = $sourceDsn -replace '(://[^/]+/)[^?]+', "`${1}$DbName"
            $bytes = New-Object byte[] 48
            [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
            $lines = @('APP_ENV=production', "DATABASE_URL=$pilotDsn", "JWT_SECRET=$([Convert]::ToBase64String($bytes))",
                'HOST=0.0.0.0', "PORT=$Port", "LOG_DIR=$dataPath\logs", "FILESTORE_DIR=$store",
                'REFRESH_COOKIE_NAME=mnx_refresh_pilot', 'REFRESH_COOKIE_SECURE=false')
            # 운영에서 이어받는 것은 이것뿐이다. 포털 · SP 의 비밀은 안 가져온다.
            foreach ($name in @('SIGNUP_EMAIL_DOMAINS', 'EMBEDDING_BACKEND', 'OLLAMA_BASE_URL', 'EMBEDDING_MODEL', 'EMBEDDING_DIM')) {
                $value = Read-EnvValue $sourceEnv $name
                if ($value) { $lines += "$name=$value" }
            }
            [IO.File]::WriteAllLines($stagedEnv, $lines, (New-Object Text.UTF8Encoding $false))
        }

        Stop-Pilot
        if (Test-Path $AppPath) {
            $old = $AppPath + '_old'
            if (Test-Path $old) { Remove-Item -Recurse -Force $old }
            [IO.Directory]::Move($AppPath, $old)
        }
        [IO.Directory]::Move($staging, $AppPath)
        Write-Log "코드 배치: $AppPath"

        if (-not $PythonExe) {
            try { $PythonExe = (& py -3.13 -c 'import sys; print(sys.executable)' 2>$null) } catch { }
            $sourcePython = Join-Path ($SourcePath + '_venvs') 'backend\Scripts\python.exe'
            if (-not $PythonExe -and (Test-Path $sourcePython)) {
                $PythonExe = Join-Path (& $sourcePython -c 'import sys; print(sys.base_prefix)') 'python.exe'
            }
            if (-not $PythonExe) { throw 'Python 3.13 을 찾지 못했습니다. -PythonExe 로 지정하세요.' }
        }
        & (Join-Path $AppPath 'venv_sync.ps1') -AppPath $AppPath -PythonExe $PythonExe
    }

    # --- 자료 ----------------------------------------------------------------
    if ($Action -eq 'Refresh' -or -not $haveDb) { Copy-ProductionData }

    Push-Location (Join-Path $AppPath 'backend')
    try {
        # **앱이 실제로 읽은 값**이 간이판의 것인지 본 다음에만 DB 를 고친다.
        $check = "import sys; from app.config import get_settings; s = get_settings(); a = sys.argv; " +
            "sys.exit(0 if s.database_url.split('?')[0].endswith('/' + a[1]) and s.port == int(a[2]) and str(s.filestore_dir).lower() == a[3].lower() else 3)"
        $envPort = Read-EnvValue $envFile 'PORT'
        Invoke-Native '간이판 설정 확인(DB · 포트 · 파일스토어가 간이판의 것이 아님)' { & $python -c $check $DbName $envPort $store }
        $env:PYTHONUTF8 = '1'
        Write-Log "마이그레이션: $DbName"
        Invoke-Native '마이그레이션' { & $python -m alembic upgrade head }
        # 씨앗은 deploy.ps1 과 같은 차례다. 실패해도 멈추지 않는다.
        foreach ($seed in @(@('refresh_builtins.py'), @('backfill_declared_catalog.py', '--apply'),
                @('backfill_column_evidence.py', '--apply', '--brief'), @('backfill_run_dimensions.py', '--apply', '--brief'),
                @('backfill_curve_fingerprints.py', '--apply', '--brief'), @('import_guides.py'), @('import_export_profiles.py'),
                @('import_materialtwin.py', '--apply'), @('refresh_builtins.py'), @('ensure_semantic_schema.py'))) {
            $rest = @($seed | Select-Object -Skip 1)
            Write-Log "맞추기: $($seed[0])"
            try { Invoke-Native $seed[0] { & $python "scripts\$($seed[0])" @rest | Out-Null } } catch { Write-Warning "$_ (계속합니다)" }
        }
    } finally {
        Pop-Location
    }
} finally {
    $env:PGPASSWORD = ''
    if (Test-Path $staging) { Remove-Item -Recurse -Force $staging -ErrorAction SilentlyContinue }
}

# --- 서비스 · 방화벽 -------------------------------------------------------------
$logs = Join-Path $dataPath 'logs'
New-Item -ItemType Directory -Force -Path (Split-Path $nssm), $logs | Out-Null
if (-not (Test-Path $nssm)) { Copy-Item (Join-Path $AppPath 'bin\nssm.exe') $nssm }
$postgres = @(Get-Service 'postgresql*' -ErrorAction SilentlyContinue)
foreach ($svc in $services) {
    $name = $svc.Name
    if (-not (Get-Service $name -ErrorAction SilentlyContinue)) {
        Invoke-Native "$name 등록" { & $nssm install $name $python $svc.Script | Out-Null }
    }
    $log = Join-Path $logs $svc.Log
    foreach ($entry in @(
            @('Application', $python), @('AppParameters', $svc.Script), @('AppDirectory', (Join-Path $AppPath 'backend')),
            @('Description', 'MatNexus 신규 UI 간이 운영 — 운영판(MatNexus)과 따로 돈다'), @('Start', 'SERVICE_DELAYED_AUTO_START'),
            @('AppStdout', $log), @('AppStderr', $log), @('AppRotateFiles', '1'), @('AppRotateOnline', '1'), @('AppRotateBytes', '10485760'),
            @('AppExit', 'Default', 'Restart'), @('AppRestartDelay', '10000'),
            @('AppEnvironmentExtra', 'PYTHONUTF8=1', 'PYTHONIOENCODING=utf-8'))) {
        $setArgs = @('set', $name) + $entry
        Invoke-Native "$name 설정($($entry[0]))" { & $nssm @setArgs | Out-Null }
    }
    if ($postgres.Count -eq 1) { Invoke-Native "$name 의존성" { & $nssm set $name DependOnService $postgres[0].Name | Out-Null } }
    Start-Service $name
    Write-Log "$name 시작"
}
$ruleName = "MatNexus Pilot $Port"
if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
    try {
        New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -ErrorAction Stop | Out-Null
        Write-Log "방화벽 열기: TCP $Port"
    } catch { Write-Warning "방화벽 규칙을 만들지 못했습니다: $_ — 다른 PC 에서 안 열리면 TCP $Port 인바운드를 허용하세요." }
}

# --- 확인 — 간이판이 답하고, 운영판도 여전히 답하는지 ------------------------------------
$deadline = (Get-Date).AddSeconds(120)
while (-not ($health = Test-Health $Port) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3 }
Write-Host ''
Show-Status
$sourceHealth = Test-Health ([int]$sourcePort)
Write-Host "  운영판 :$sourcePort  $(if ($sourceHealth) { "답합니다 — $($sourceHealth.version)" } elseif ($sourceWasUp) { '답이 없습니다' } else { '시작 전에도 답이 없었습니다' })"
if ($sourceWasUp -and -not $sourceHealth) { Write-Warning "운영판이 답하지 않습니다. 간이판을 먼저 멈추고(Stop-Service MatNexusPilot, MatNexusPilotWorker) 운영판을 보세요." }
if (-not $health) {
    Write-Warning "간이판이 답하지 않습니다 — $logs\service-server.log 를 보세요."
    exit 1
}
Write-Host ''
Write-Host "  접속 : http://<서버주소>:$Port/   계정과 비밀번호는 운영판과 같습니다(복사한 때의 것)."
exit 0
