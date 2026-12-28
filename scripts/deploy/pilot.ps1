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

# **화면에 나가는 글은 영어(ASCII)만 쓴다**(2026-12-28). 운영 서버의 콘솔에서 한글이 깨져 보였다 — 글꼴 ·
# 코드 페이지가 서버마다 달라 스크립트가 보장할 수 없다. 시험이 이 파일과 CI 의 출력을 함께 본다.
# PostgreSQL 도구의 안내도 영어로 받고, 한글을 찍는 파이썬 스크립트의 출력은 setup.log 로만 보낸다.
$env:PGOPTIONS = '-c client_min_messages=warning'
$env:LC_MESSAGES = 'C'
trap { Write-Host "ERROR: $_" -ForegroundColor Red; exit 1 }

foreach ($pair in @(@('SourcePath', $SourcePath), @('AppPath', $AppPath), @('DbName', $DbName),
        @('ZipPath', $ZipPath), @('PythonExe', $PythonExe), @('PgBin', $PgBin))) {
    if ($pair[1] -and $pair[1].StartsWith('-')) {
        throw "-$($pair[0]) got the value '$($pair[1])'. Use a single dash for parameters. Nothing was changed."
    }
}

function Write-Log([string]$m) { Write-Host "[$(Get-Date -Format 'HH:mm:ss')] $m" }

# 5.1 은 네이티브 명령의 stderr 한 줄을 종료성 오류로 바꾼다 — 종료 코드로만 판정한다.
function Invoke-Native {
    param([Parameter(Mandatory = $true)][string]$What, [Parameter(Mandatory = $true)][scriptblock]$Command, [int]$MaxOk = 0)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & $Command; $code = $LASTEXITCODE } finally { $ErrorActionPreference = $previous }
    if ($code -gt $MaxOk -or $code -lt 0) { throw "$What failed (exit $code)" }
}

# 파이썬의 말은 UTF-8 로 받아 파일에 남긴다. 화면에는 성패만 나간다.
function Invoke-Python([string]$What, [string[]]$Arguments) {
    $log = Join-Path $dataPath 'logs\setup.log'
    New-Item -ItemType Directory -Force -Path (Split-Path $log) | Out-Null
    $env:PYTHONUTF8 = '1'
    $encoding = [Console]::OutputEncoding
    try {
        try { [Console]::OutputEncoding = New-Object Text.UTF8Encoding $false } catch { }
        Invoke-Native "$What (see $log)" { & $python @Arguments 2>&1 | ForEach-Object { "$_" } | Out-File -Append -Encoding utf8 $log }
    } finally {
        try { [Console]::OutputEncoding = $encoding } catch { }
    }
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
        try { $answer = "$(Read-Host "$Question (press Enter for $Default)")".Trim() } catch { $answer = '' }
        if (-not $answer) { $answer = $Default }
        $why = & $Problem $answer
        if (-not $why) { return $answer }
        Write-Host "  $why Try again." -ForegroundColor Yellow
    }
    throw 'No usable answer. Nothing was changed.'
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
    throw "The pilot is already installed at $installed. Run without -AppPath. To move it, run -Action Uninstall first."
}
if (-not $AppPath) { $AppPath = $installed }
if (-not $AppPath -and $Action -ne 'Install') { Write-Host 'The pilot is not installed.'; exit 0 }

function Get-SourceStore {
    $path = Read-EnvValue $sourceEnv 'FILESTORE_DIR'
    if (-not $path) { $path = 'filestore' }
    if (-not [IO.Path]::IsPathRooted($path)) { $path = Join-Path (Join-Path $SourcePath 'backend') $path }
    return $path
}
$sourceEnv = Join-Path $SourcePath 'backend\.env'

# --- 드라이브 — 처음 설치할 때 묻는다 ------------------------------------------------
if (-not $AppPath) {
    if (-not (Test-Path $sourceEnv)) { throw "Production not found: $sourceEnv. Give its folder with -SourcePath." }
    $drives = @([IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Fixed' -and $_.IsReady })
    $storeBytes = 0
    if (Test-Path (Get-SourceStore)) {
        $storeBytes = (Get-ChildItem (Get-SourceStore) -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
    }
    $needGb = [math]::Round($storeBytes / 1GB + 5, 1)
    Write-Host "Drives (needs about ${needGb}GB for the program and a copy of the attachments; the database stays on the PostgreSQL drive):"
    foreach ($one in $drives) {
        Write-Host ("  {0}  free {1:N1}GB / total {2:N1}GB" -f $one.Name.Substring(0, 2), ($one.AvailableFreeSpace / 1GB), ($one.TotalSize / 1GB))
    }
    $letter = Read-Choice 'Install drive' ($SourcePath.Substring(0, 1).ToUpper()) {
        param($answer)
        $picked = $drives | Where-Object { $answer -match '^[A-Za-z]:?\\?$' -and $_.Name[0] -eq $answer.ToUpper()[0] }
        if (-not $picked) { "'$answer' is not a drive in the list above." }
        elseif ($picked.AvailableFreeSpace / 1GB -lt $needGb) { "Not enough free space on $answer." }
    }
    $AppPath = $letter.Substring(0, 1).ToUpper() + ':\Server\MNX-UI'
    Write-Log "Install location: $AppPath"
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
        Write-Host ("  {0,-20} {1}" -f $svc.Name, $(if ($found) { $found.Status } else { 'not registered' }))
    }
    if (-not (Test-Path $envFile)) { Write-Host "  The pilot is not installed: $AppPath"; return }
    $at = [int](Read-EnvValue $envFile 'PORT')
    $health = Test-Health $at
    Write-Host "  Pilot      :$at  $(if ($health) { "OK - $($health.version), DB $($health.database)" } else { 'no answer' })"
    Write-Host "  Logs       $dataPath\logs"
}

function Stop-Pilot {
    foreach ($name in @('MatNexusPilotWorker', 'MatNexusPilot')) {
        $found = Get-Service $name -ErrorAction SilentlyContinue
        if ($found -and $found.Status -ne 'Stopped') { Stop-Service $name -Force -WarningAction SilentlyContinue; Write-Log "$name stopped" }
    }
}

if ($Action -eq 'Status') { Show-Status; exit 0 }

# --- 시작 전 확인 — 여기서 걸리면 아무것도 바뀌지 않는다 ------------------------------
$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this in an administrator PowerShell.'
}
# 접두가 같으면 운영의 _data · _venvs · _prev 와 겹칠 수 있고, deploy.ps1 의 「폴더를 잡고 있는 것」
# 찾기도 두 벌을 못 가른다.
if ($AppPath.StartsWith($SourcePath, [StringComparison]::OrdinalIgnoreCase) -or
    $SourcePath.StartsWith($AppPath, [StringComparison]::OrdinalIgnoreCase)) {
    throw "-AppPath ($AppPath) overlaps the production folder ($SourcePath). Use a name that starts differently, such as C:\Server\MNX-UI."
}

if ($Action -eq 'Uninstall') {
    Stop-Pilot
    foreach ($svc in $services) {
        if (Get-Service $svc.Name -ErrorAction SilentlyContinue) {
            Invoke-Native "Removing $($svc.Name)" { & $nssm remove $svc.Name confirm | Out-Null }
        }
    }
    Get-NetFirewallRule -DisplayName 'MatNexus Pilot *' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    Write-Host ''
    Write-Host 'The pilot services and firewall rule are removed. The data is kept. Delete it by hand if you do not need it:'
    Write-Host "  Folders : $AppPath, ${AppPath}_venvs, ${AppPath}_data, ${AppPath}_tools"
    Write-Host "  DB   : $DbName"
    exit 0
}

if (-not (Test-Path $sourceEnv)) { throw "Production not found: $sourceEnv. Give its folder with -SourcePath." }
if ($DbName -cnotmatch '^[a-z][a-z0-9_]{0,50}$') { throw "-DbName may use only lowercase letters, digits and underscores: $DbName" }

# 환경변수는 .env 를 이긴다 — 서버 전체에 걸려 있으면 간이판이 운영 DB 를 볼 수 있다.
foreach ($name in @('DATABASE_URL', 'PORT', 'HOST', 'FILESTORE_DIR', 'LOG_DIR', 'JWT_SECRET', 'APP_ENV', 'REFRESH_COOKIE_NAME')) {
    if ([Environment]::GetEnvironmentVariable($name, 'Machine')) {
        throw "The system environment variable $name is set, so the pilot could follow production settings. Remove it and run again."
    }
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}

$sourceDsn = Read-EnvValue $sourceEnv 'DATABASE_URL'
if ($sourceDsn -notmatch '://(?<user>[^:]+):(?<pw>[^@]*)@(?<host>[^:/]+):(?<port>\d+)/(?<db>[^?]+)') {
    throw "Could not read DATABASE_URL from $sourceEnv"
}
$dbUser = [uri]::UnescapeDataString($Matches['user']); $dbPassword = [uri]::UnescapeDataString($Matches['pw'])
$dbHost = $Matches['host']; $dbPort = $Matches['port']; $sourceDb = $Matches['db']
if ($DbName -eq $sourceDb) { throw "-DbName is the production database ($sourceDb)." }

$sourcePort = Read-EnvValue $sourceEnv 'PORT'
if (-not $sourcePort) { $sourcePort = 8010 }
$sourceMcpPort = Read-EnvValue $sourceEnv 'MCP_PORT'
if (-not $sourceMcpPort) { $sourceMcpPort = 8012 }

# 못 쓰는 까닭. 쓸 수 있으면 빈 값이다. 운영판의 것은 **지금 멈춰 있어도** 비켜 간다.
function Get-PortProblem([string]$answer) {
    $at = 0
    [void][int]::TryParse($answer, [ref]$at)
    if ($at -lt 1024 -or $at -gt 65535) { return 'The port must be a number from 1024 to 65535.' }
    if ($at -eq [int]$sourcePort) { return "$at is the production port." }
    if ($at -eq [int]$sourceMcpPort) { return "$at is the production AI (MCP) port." }
    if (-not (Test-PortFree $at)) { return "Port $at is already in use." }
    return ''
}

$sourceStore = Get-SourceStore
$store = Join-Path $dataPath 'filestore'

# 이 폴더 · DB 가 간이판의 것인가. 아니면 손대지 않는다.
$ours = $marked -and $installedDb -eq $DbName
if ((Test-Path $AppPath) -and -not $ours) {
    throw "$AppPath already exists and is not a pilot using database $DbName. Give another -AppPath, or the -DbName used before."
}

# --- 포트 — 처음 설치할 때 묻는다 ---------------------------------------------------
if ($ours) {
    $kept = [int](Read-EnvValue $envFile 'PORT')
    if ($PSBoundParameters.ContainsKey('Port') -and $Port -ne $kept) {
        Write-Warning "The pilot keeps its port $kept. -Port $Port only applies to a first install."
    }
    $Port = $kept
} else {
    $free = 8020
    while ($free -lt 8120 -and (Get-PortProblem "$free")) { $free++ }
    if ($PSBoundParameters.ContainsKey('Port')) {
        $problem = Get-PortProblem "$Port"
        if ($problem) { throw "$problem Free port: $free" }
    } else {
        $Port = [int](Read-Choice 'Port number' "$free" ${function:Get-PortProblem})
    }
    Write-Log "Port $Port is free."
}

# --- PostgreSQL 도구 — 서버와 같은 판을 쓴다 --------------------------------------
$bins = @()
if ($PgBin) { $bins += $PgBin } else {
    $bins += @(Get-CimInstance Win32_Service -Filter "Name LIKE 'postgresql%'" | ForEach-Object {
            if ($_.PathName -match '^"?(.+?)\\pg_ctl') { $Matches[1] } })
    $bins += @(Get-ChildItem 'C:\Program Files\PostgreSQL\*\bin' -Directory -ErrorAction SilentlyContinue | ForEach-Object { $_.FullName })
}
$bins = @($bins | Where-Object { Test-Path (Join-Path $_ 'psql.exe') } | Select-Object -Unique)
if (-not $bins) { throw 'PostgreSQL bin folder not found. Give it with -PgBin.' }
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
        Write-Log "Dumping the production database (read only): $sourceDb"
        Invoke-Native 'pg_dump' { & (Join-Path $script:pg 'pg_dump.exe') @connect -Fc -f $dump $sourceDb }
        Write-Log "Creating the pilot database: $DbName"
        Invoke-Sql 'postgres' "drop database if exists $made" | Out-Null
        Invoke-Sql 'postgres' "create database $made template template0 encoding 'UTF8'" | Out-Null
        Invoke-Native 'pg_restore' { & (Join-Path $script:pg 'pg_restore.exe') @connect --no-owner --no-privileges -d $made $dump }
    } finally {
        Remove-Item -Force $dump -ErrorAction SilentlyContinue
    }
    if (Test-Path $sourceStore) {
        Write-Log "Copying attachments (read only): $sourceStore -> $store"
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
    # lc_messages 는 슈퍼유저만 바꾼다 — 아니면 접속이 통째로 거절된다.
    if ((Invoke-Sql 'postgres' 'select rolsuper from pg_roles where rolname = current_user') -eq 't') { $env:PGOPTIONS += ' -c lc_messages=C' }
    if ($same) { $script:pg = $same } else { throw "Tools for PostgreSQL $major not found. Give that version's bin folder with -PgBin." }
    Write-Log "PostgreSQL $major, tools: $script:pg"

    $haveDb = (Invoke-Sql 'postgres' "select 1 from pg_database where datname = '$DbName'") -eq '1'
    # 제거하고 다시 깔면 옛 DB 가 남아 있다 — 덮지 않고 다음 이름으로 간다.
    for ($n = 2; $haveDb -and $autoDb; $n++) {
        Write-Log "Database $DbName already exists and is kept. Using another name."
        $DbName = "matnexus_pilot$n"
        $haveDb = (Invoke-Sql 'postgres' "select 1 from pg_database where datname = '$DbName'") -eq '1'
    }
    if ($haveDb -and -not $ours) { throw "Database $DbName already exists and will not be overwritten. Give another -DbName." }
    if ($Action -eq 'Refresh') {
        if (-not $ours) { throw 'The pilot is not installed yet.' }
        if (-not $Force) { throw "This deletes everything entered in the pilot (requests, cards) and copies production again. Add -Force to confirm." }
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
            if ($free -lt $need) { throw "$drive has ${free}GB free, but the copy of production needs ${need}GB." }
            Write-Log "$drive free ${free}GB (needs ${need}GB)"
        }
    }

    # --- 코드 ----------------------------------------------------------------
    if ($Action -eq 'Install') {
        if (-not $ZipPath) { $ZipPath = Join-Path $PSScriptRoot 'deploy_package.zip' }
        if (-not (Test-Path $ZipPath)) { throw "Package not found: $ZipPath" }
        if (Test-Path $staging) { Remove-Item -Recurse -Force $staging }
        Write-Log "Extracting: $staging"
        Expand-Archive -Path $ZipPath -DestinationPath $staging -Force
        foreach ($must in @('backend\run.py', 'backend\packages', 'frontend\dist\index.html', 'venv_sync.ps1', 'bin\nssm.exe')) {
            if (-not (Test-Path (Join-Path $staging $must))) { throw "The package has no $must." }
        }
        # 운영 DB 가 이 코드보다 새 판이면 사본에 마이그레이션을 못 건다 — 복사하기 전에 안다.
        $at = Invoke-Sql $(if ($haveDb) { $DbName } else { $sourceDb }) 'select version_num from alembic_version'
        $known = Get-ChildItem (Join-Path $staging 'backend\migrations\versions') -Filter '*.py' |
            Select-String -Pattern "^revision\b.*[`"']$at[`"']" -List
        if (-not $known) {
            throw "Production is newer than this package (database revision $at). A new package for that version is needed."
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
        Write-Log "Program placed: $AppPath"

        if (-not $PythonExe) {
            try { $PythonExe = (& py -3.13 -c 'import sys; print(sys.executable)' 2>$null) } catch { }
            $sourcePython = Join-Path ($SourcePath + '_venvs') 'backend\Scripts\python.exe'
            if (-not $PythonExe -and (Test-Path $sourcePython)) {
                $PythonExe = Join-Path (& $sourcePython -c 'import sys; print(sys.base_prefix)') 'python.exe'
            }
            if (-not $PythonExe) { throw 'Python 3.13 not found. Give python.exe with -PythonExe.' }
        }
        Write-Log 'Installing Python packages (about a minute)'
        # venv_sync 는 한글로 말한다 — 화면 대신 결과만 본다. stderr 는 돌리지 않는다(5.1 이 pip 의 경고를 오류로 바꾼다).
        try { & (Join-Path $AppPath 'venv_sync.ps1') -AppPath $AppPath -PythonExe $PythonExe 3>$null 6>$null | Out-Null } catch {
            throw "Python packages could not be installed. For details run: & '$AppPath\venv_sync.ps1' -AppPath '$AppPath' -PythonExe '$PythonExe'"
        }
    }

    # --- 자료 ----------------------------------------------------------------
    if ($Action -eq 'Refresh' -or -not $haveDb) { Copy-ProductionData }

    Push-Location (Join-Path $AppPath 'backend')
    try {
        # **앱이 실제로 읽은 값**이 간이판의 것인지 본 다음에만 DB 를 고친다.
        $check = "import sys; from app.config import get_settings; s = get_settings(); a = sys.argv; " +
            "sys.exit(0 if s.database_url.split('?')[0].endswith('/' + a[1]) and s.port == int(a[2]) and str(s.filestore_dir).lower() == a[3].lower() else 3)"
        $envPort = Read-EnvValue $envFile 'PORT'
        Invoke-Native 'Check that the pilot uses its own database, port and attachments' { & $python -c $check $DbName $envPort $store }
        Write-Log "Migrating: $DbName"
        Invoke-Python 'Migration' @('-m', 'alembic', 'upgrade', 'head')
        # 씨앗은 deploy.ps1 과 같은 차례다. 실패해도 멈추지 않는다.
        foreach ($seed in @(@('refresh_builtins.py'), @('backfill_declared_catalog.py', '--apply'),
                @('backfill_column_evidence.py', '--apply', '--brief'), @('backfill_run_dimensions.py', '--apply', '--brief'),
                @('backfill_curve_fingerprints.py', '--apply', '--brief'), @('import_guides.py'), @('import_export_profiles.py'),
                @('import_materialtwin.py', '--apply'), @('refresh_builtins.py'), @('ensure_semantic_schema.py'))) {
            $rest = @($seed | Select-Object -Skip 1)
            Write-Log "Seeding: $($seed[0])"
            try { Invoke-Python $seed[0] (@("scripts\$($seed[0])") + $rest) } catch { Write-Warning "$_ (continuing)" }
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
        Invoke-Native "Registering $name" { & $nssm install $name $python $svc.Script | Out-Null }
    }
    $log = Join-Path $logs $svc.Log
    foreach ($entry in @(
            @('Application', $python), @('AppParameters', $svc.Script), @('AppDirectory', (Join-Path $AppPath 'backend')),
            @('Description', 'MatNexus new UI pilot. Runs apart from the production MatNexus service.'), @('Start', 'SERVICE_DELAYED_AUTO_START'),
            @('AppStdout', $log), @('AppStderr', $log), @('AppRotateFiles', '1'), @('AppRotateOnline', '1'), @('AppRotateBytes', '10485760'),
            @('AppExit', 'Default', 'Restart'), @('AppRestartDelay', '10000'),
            @('AppEnvironmentExtra', 'PYTHONUTF8=1', 'PYTHONIOENCODING=utf-8'))) {
        $setArgs = @('set', $name) + $entry
        Invoke-Native "Setting $name ($($entry[0]))" { & $nssm @setArgs | Out-Null }
    }
    if ($postgres.Count -eq 1) { Invoke-Native "Setting $name (dependency)" { & $nssm set $name DependOnService $postgres[0].Name | Out-Null } }
    Start-Service $name
    Write-Log "$name started"
}
$ruleName = "MatNexus Pilot $Port"
if (-not (Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue)) {
    try {
        New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP -LocalPort $Port -ErrorAction Stop | Out-Null
        Write-Log "Firewall opened: TCP $Port"
    } catch { Write-Warning "Could not add a firewall rule: $_ If other PCs cannot connect, allow inbound TCP $Port." }
}

# --- 확인 — 간이판이 답하고, 운영판도 여전히 답하는지 ------------------------------------
$deadline = (Get-Date).AddSeconds(120)
while (-not ($health = Test-Health $Port) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 3 }
Write-Host ''
Show-Status
$sourceHealth = Test-Health ([int]$sourcePort)
Write-Host "  Production :$sourcePort  $(if ($sourceHealth) { "OK - $($sourceHealth.version)" } elseif ($sourceWasUp) { 'no answer' } else { 'no answer (also before this run)' })"
if ($sourceWasUp -and -not $sourceHealth) { Write-Warning "Production does not answer. Stop the pilot first (Stop-Service MatNexusPilot, MatNexusPilotWorker), then check production." }
if (-not $health) {
    Write-Warning "The pilot does not answer. See $logs\service-server.log"
    exit 1
}
Write-Host ''
Write-Host "  Open http://<server>:$Port/ and sign in with your production account and password."
exit 0
