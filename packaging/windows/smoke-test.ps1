# SPDX-License-Identifier: GPL-3.0-or-later
[CmdletBinding()]
param([ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version = '1.3.0')
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'Native Windows/PowerShell 7 required' }
$Root = (Resolve-Path "$PSScriptRoot/../..").Path
$Installer = "$Root/dist/nvclean-$Version-windows-x64-setup.exe"
if (-not (Test-Path $Installer)) { throw 'Installer missing' }
$TestRoot = Join-Path ([IO.Path]::GetTempPath()) ('nvclean-smoke-' + [guid]::NewGuid())
$InstallDir = Join-Path $TestRoot 'Installed app with spaces'
$SavedLocal = $env:LOCALAPPDATA
$SavedPath = $env:PATH
$UninstallSucceeded = $false
function Invoke-TestProcess([string]$Exe, [string[]]$Arguments, [int]$Expected = 0) {
    $p = Start-Process -FilePath $Exe -ArgumentList $Arguments -PassThru
    if (-not $p.WaitForExit(120000)) { $p.Kill($true); throw 'Test process timed out' }
    if ($p.ExitCode -ne $Expected) { throw "Unexpected exit $($p.ExitCode) from $Exe" }
}
New-Item -ItemType Directory $TestRoot | Out-Null
try {
    # Never overwrite a registered real installation or its uninstaller.
    $UninstallKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\{6B958817-A4C6-47EE-81E7-41E775B229A0}_is1'
    if (Test-Path $UninstallKey) { throw 'Existing nvclean installation: use a clean test account/runner' }
    $env:LOCALAPPDATA = Join-Path $TestRoot 'user-data'
    $Preferences = Join-Path $env:LOCALAPPDATA 'nvclean/config.json'
    New-Item -ItemType Directory (Split-Path $Preferences) -Force | Out-Null
    $Sentinel = '{"schema_version":1,"mic_id":null,"output_id":null,"last_positive_intensity":0.5}'
    [IO.File]::WriteAllText($Preferences, $Sentinel)
    $Before = (Get-FileHash $Preferences).Hash
    Invoke-TestProcess $Installer @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',
        '/CURRENTUSER','/NOICONS', "/DIR=`"$InstallDir`"", "/LOG=`"$TestRoot/install.log`"")
    foreach ($file in @('nvclean-app.exe','nvclean-engine.exe','native/rnnoise.dll','SOURCE/build-manifest.json')) {
        if (-not (Test-Path "$InstallDir/$file")) { throw "Installed payload missing $file" }
    }
    # Runner Python invokes the checks; child PATH is sanitized by helper.
    & python "$PSScriptRoot/check-runtime.py" --stage $InstallDir
    if ($LASTEXITCODE -ne 0) { throw 'Installed application checks failed' }
    # Upgrade same version in place, no launch or capture.
    Invoke-TestProcess $Installer @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',
        '/CURRENTUSER','/NOICONS', "/DIR=`"$InstallDir`"")
    Invoke-TestProcess "$InstallDir/unins000.exe" @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
    # Inno may leave its original EXE briefly while the detached uninstaller
    # finishes deleting itself. Exit 0 is the authoritative success checkpoint.
    $UninstallSucceeded = $true
    if (Test-Path "$InstallDir/nvclean-app.exe") { throw 'App survived uninstall' }
    if (-not (Test-Path $Preferences) -or (Get-FileHash $Preferences).Hash -ne $Before) {
        throw 'Preferences changed/removed during install-test-uninstall'
    }
    $Orphans = @(Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($TestRoot, [StringComparison]::OrdinalIgnoreCase)
    })
    if ($Orphans.Count) { throw 'Test left a child process running' }
    Write-Output 'Installer, upgrade, Tcl/Tk GUI, offline checks and uninstall passed; audio NOT TESTED.'
} finally {
    # Cleanup only this invocation's explicitly-owned install/processes. Keep
    # test data/logs as evidence; never delete the real user's preferences.
    Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and $_.ExecutablePath.StartsWith($TestRoot, [StringComparison]::OrdinalIgnoreCase)
    } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
    try {
        if (-not $UninstallSucceeded -and (Test-Path "$InstallDir/unins000.exe")) {
            Invoke-TestProcess "$InstallDir/unins000.exe" @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
        }
    } catch {
        # Best-effort fallback only: do not mask the original test failure.
        # The uninstall in the test body still requires exit 0 and asserts the
        # payload was removed, preferences preserved and no children remain.
        Write-Warning "Smoke-test cleanup uninstall failed: $_"
    } finally {
        $env:LOCALAPPDATA = $SavedLocal
        $env:PATH = $SavedPath
        Write-Output "Smoke-test evidence retained in $TestRoot"
    }
}
