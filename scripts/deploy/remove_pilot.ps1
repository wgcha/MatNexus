<#
간이판(pilot.ps1)을 완전히 지운다 — 서비스 · 방화벽 규칙 · 폴더 · DB. **되살릴 수 없다.**

    .\remove_pilot.ps1           # 무엇을 지울지 보여 주기만 한다
    .\remove_pilot.ps1 -Delete   # 같은 목록을 보여 주고 DELETE 를 입력받은 뒤 지운다

`pilot.ps1 -Action Uninstall` 은 서비스만 빼고 자료를 남긴다. 여기는 그 뒤에 남는 것까지 치운다 — 드라이브를
옮겨 깔면 옛 폴더와 옛 DB(matnexus_pilot, matnexus_pilot2 …)가 함께 남는다.

**운영판을 지우지 않게** 이름을 넓게 잡지 않는다: 폴더는 `<드라이브>:\Server\MNX-UI` 와 그 _venvs · _data · _tools ·
_old · _staging, DB 는 `matnexus_pilot` 과 뒤에 숫자가 붙은 것(과 만들다 만 _new)뿐이다. 운영판의 .env 가 그 폴더나 DB 를 가리키면 멈춘다.
화면 글은 영어(ASCII)만 쓴다(pilot.ps1 과 같은 까닭). 관리자 PowerShell 에서 실행한다.
#>

param([switch]$Delete)

$ErrorActionPreference = 'Stop'
trap { Write-Host "ERROR: $_" -ForegroundColor Red; exit 1 }

$principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Run this in an administrator PowerShell. Nothing was changed.'
}

# --- 운영판 — 접속 정보를 읽고, 지울 것과 겹치지 않는지 본다 ---------------------------
$service = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\MatNexus\Parameters' -ErrorAction SilentlyContinue
if (-not $service) { throw 'The production service (MatNexus) was not found. Nothing was changed.' }
$prodBackend = $service.AppDirectory
$envText = Get-Content (Join-Path $prodBackend '.env') -Raw -Encoding UTF8
if ($envText -notmatch '(?m)^\s*DATABASE_URL\s*=\s*["'']?[^:\s]+://(?<user>[^:]+):(?<pw>[^@]*)@(?<host>[^:/]+):(?<port>\d+)/(?<db>[^?\s"'']+)') {
    throw 'Could not read DATABASE_URL of production. Nothing was changed.'
}
$connect = @('-h', $Matches['host'], '-p', $Matches['port'], '-U', [uri]::UnescapeDataString($Matches['user']))
$env:PGPASSWORD = [uri]::UnescapeDataString($Matches['pw'])
$prodDb = $Matches['db']
if ("$prodBackend`n$envText" -match 'MNX-UI' -or $prodDb -match '^matnexus_pilot') {
    throw 'Production points to a pilot folder or database. Nothing was changed.'
}

$psql = $null
foreach ($one in @(Get-CimInstance Win32_Service -Filter "Name LIKE 'postgresql%'")) {
    if ($one.PathName -match '^"?(?<bin>.+?)\\pg_ctl' -and (Test-Path (Join-Path $Matches['bin'] 'psql.exe'))) {
        $psql = Join-Path $Matches['bin'] 'psql.exe'
    }
}
if (-not $psql) { throw 'psql.exe was not found. Nothing was changed.' }
function Sql([string]$query) {
    # 5.1 은 네이티브 명령의 stderr 한 줄을 종료성 오류로 바꾼다 — 종료 코드로만 판정한다.
    $ErrorActionPreference = 'Continue'
    $out = & $psql @connect -d postgres -w -v ON_ERROR_STOP=1 -tAc $query
    if ($LASTEXITCODE -ne 0) { throw "psql failed: $query" }
    return @($out | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
}

# --- 지울 것 ------------------------------------------------------------------------
$services = @(Get-Service MatNexusPilotWorker, MatNexusPilot -ErrorAction SilentlyContinue)
$folders = @([IO.DriveInfo]::GetDrives() | Where-Object { $_.DriveType -eq 'Fixed' -and $_.IsReady } | ForEach-Object {
        foreach ($tail in '', '_venvs', '_data', '_tools', '_old', '_staging') { "$($_.Name)Server\MNX-UI$tail" }
    } | Where-Object { Test-Path -LiteralPath $_ -PathType Container })
$databases = @(Sql "select datname from pg_database where datname ~ '^matnexus_pilot[0-9]*(_new)?$' order by 1")

Write-Host ''
Write-Host "KEEP    production  $(Split-Path -Parent $prodBackend)   DB $prodDb"
Write-Host ''
foreach ($one in $services) {
    $at = (Get-ItemProperty "HKLM:\SYSTEM\CurrentControlSet\Services\$($one.Name)\Parameters" -ErrorAction SilentlyContinue).AppDirectory
    Write-Host "DELETE  service     $($one.Name)  ($at)"
}
foreach ($one in $folders) { Write-Host "DELETE  folder      $one" }
foreach ($one in $databases) { Write-Host "DELETE  database    $one  ($(Sql "select pg_size_pretty(pg_database_size('$one'))"))" }
Write-Host ''
if ($services.Count + $folders.Count + $databases.Count -eq 0) { Write-Host 'Nothing is left of the pilot.'; exit 0 }
if (-not $Delete) { Write-Host 'This was only a list. Nothing was changed. To delete these, run again with -Delete.'; exit 0 }

Write-Host 'Everything entered only in the pilot will be lost. This cannot be undone.' -ForegroundColor Yellow
if ((Read-Host 'Type DELETE to continue') -cne 'DELETE') { Write-Host 'Cancelled. Nothing was changed.'; exit 1 }

# --- 지우기 -------------------------------------------------------------------------
foreach ($one in $services) {
    if ($one.Status -ne 'Stopped') { Stop-Service $one.Name -Force -WarningAction SilentlyContinue }
    & sc.exe delete $one.Name | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not remove the service $($one.Name)." }
    Write-Host "deleted service   $($one.Name)"
}
Get-NetFirewallRule -DisplayName 'MatNexus Pilot *' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
foreach ($one in $databases) {
    Sql "select pg_terminate_backend(pid) from pg_stat_activity where datname = '$one' and pid <> pg_backend_pid()" | Out-Null
    Sql "drop database $one" | Out-Null
    Write-Host "deleted database  $one"
}
foreach ($one in $folders) {
    # 서비스가 막 내려간 직후에는 파일이 잠깐 잠겨 있다. 260자를 넘는 경로는 rd 가 지운다.
    for ($try = 0; $try -lt 5 -and (Test-Path -LiteralPath $one); $try++) {
        & cmd.exe /c "rd /s /q `"$one`" 2>nul"
        if (Test-Path -LiteralPath $one) { Start-Sleep 3 }
    }
    if (Test-Path -LiteralPath $one) { Write-Host "NOT deleted (a file is in use): $one" -ForegroundColor Yellow; $left = $true }
    else { Write-Host "deleted folder    $one" }
}
$env:PGPASSWORD = ''
if ($left) { Write-Host 'Close programs that use the folder above and run this again.'; exit 1 }
Write-Host ''
Write-Host 'The pilot is completely removed. Production was not touched.'
exit 0
