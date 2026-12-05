<#
.SYNOPSIS
  Install the DuckDB ODBC driver (same version as the Docker image) and create
  a read-only User DSN that Power BI Desktop uses to import the dds schema.

.DESCRIPTION
  1. Downloads duckdb_odbc-windows-amd64.zip v$OdbcVersion from GitHub into
     %LOCALAPPDATA%\duckdb_odbc\v$OdbcVersion (kept there: the driver DLL is
     loaded from this folder).
  2. Runs odbc_install.exe (shows a UAC prompt: admin rights are required).
  3. Creates/updates the 64-bit User DSN $DsnName:
        Driver      = DuckDB Driver
        Database    = <repo>\warehouse\nyc_taxi.duckdb
        access_mode = read_only
  4. Opens the DSN and runs SELECT version() to prove the connection works.

  Run from the repo root in Windows PowerShell:
      powershell -ExecutionPolicy Bypass -File scripts\windows\setup_duckdb_odbc.ps1

.NOTES
  Keep $OdbcVersion in sync with DUCKDB_VERSION in .env / docker/mage/requirements.txt.
#>
param(
    [string]$OdbcVersion = "1.5.6.0",
    [string]$DsnName     = "NYC_Taxi_DW",
    [string]$Database    = (Join-Path (Resolve-Path "$PSScriptRoot\..\..").Path "warehouse\nyc_taxi.duckdb"),
    [switch]$SkipInstall
)

$ErrorActionPreference = "Stop"
$DriverName = "DuckDB Driver"

if (-not [Environment]::Is64BitProcess) {
    throw "Run this in 64-bit PowerShell (Power BI Desktop is 64-bit and needs the 64-bit driver)."
}

# ---------------------------------------------------------------- 1. download
$InstallDir = Join-Path $env:LOCALAPPDATA "duckdb_odbc\v$OdbcVersion"
if (-not $SkipInstall) {
    if (-not (Test-Path (Join-Path $InstallDir "odbc_install.exe"))) {
        New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
        $zip = Join-Path $env:TEMP "duckdb_odbc-windows-amd64-$OdbcVersion.zip"
        $url = "https://github.com/duckdb/duckdb-odbc/releases/download/v$OdbcVersion/duckdb_odbc-windows-amd64.zip"
        Write-Host "Downloading $url"
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
        Expand-Archive -Path $zip -DestinationPath $InstallDir -Force
        Remove-Item $zip
    }

    # ------------------------------------------------------------ 2. install
    Write-Host "Running odbc_install.exe (accept the UAC prompt)..."
    $p = Start-Process -FilePath (Join-Path $InstallDir "odbc_install.exe") -WorkingDirectory $InstallDir -Verb RunAs -Wait -PassThru
    if ($p.ExitCode -ne 0) { throw "odbc_install.exe exited with code $($p.ExitCode)" }
}

$drv = Get-OdbcDriver -Name $DriverName -Platform "64-bit" -ErrorAction SilentlyContinue
if (-not $drv) { throw "'$DriverName' (64-bit) is not registered. Re-run without -SkipInstall." }
$driverDll = $drv.Attribute["Driver"]
Write-Host "Driver registered: $driverDll"
if ($driverDll -notlike "*v$OdbcVersion*") {
    Write-Warning "Registered driver DLL is not from v$OdbcVersion. The installer sometimes keeps an old path; re-run the install step."
}

# ---------------------------------------------------------------- 3. DSN
if (-not (Test-Path $Database)) {
    Write-Warning "$Database does not exist yet. Create it first: docker compose run --rm shell -c `"python scripts/check_env.py`""
}
if (Get-OdbcDsn -Name $DsnName -DsnType User -Platform "64-bit" -ErrorAction SilentlyContinue) {
    Set-OdbcDsn -Name $DsnName -DsnType User -Platform "64-bit" -SetPropertyValue @("Database=$Database")
    Write-Host "Updated User DSN $DsnName"
} else {
    Add-OdbcDsn -Name $DsnName -DriverName $DriverName -DsnType User -Platform "64-bit" -SetPropertyValue @("Database=$Database")
    Write-Host "Created User DSN $DsnName"
}
# The DuckDB driver's DSN setup only persists "database"; extra keys passed to
# Add-/Set-OdbcDsn are dropped. Write access_mode straight into the DSN's
# registry key (same as an odbc.ini entry), which the driver does honour.
Set-ItemProperty -Path "HKCU:\Software\ODBC\ODBC.INI\$DsnName" -Name "access_mode" -Value "read_only"

# ---------------------------------------------------------------- 4. test
$conn = New-Object System.Data.Odbc.OdbcConnection("DSN=$DsnName")
try {
    $conn.Open()
    $cmd = $conn.CreateCommand()
    $cmd.CommandText = "SELECT version() AS v, current_setting('access_mode') AS mode, (SELECT string_agg(schema_name, ', ' ORDER BY schema_name) FROM information_schema.schemata WHERE catalog_name = current_database()) AS schemas"
    $r = $cmd.ExecuteReader()
    [void]$r.Read()
    $mode = [string]$r["mode"]
    Write-Host ("OK  DuckDB {0} via ODBC | access_mode: {1} | schemas: {2}" -f $r["v"], $mode, $r["schemas"]) -ForegroundColor Green
    $r.Close()
    if ($mode -ne "read_only") {
        throw "DSN is not read-only (access_mode=$mode): Power BI would take a write lock and block the ETL."
    }
} catch {
    Write-Host "Connection test failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "If the message mentions a lock / 'being used by another process': a container is writing the file. Wait for the Mage/dbt run to finish, then retry."
    exit 1
} finally {
    $conn.Close()
}
