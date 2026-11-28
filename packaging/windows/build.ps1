# SPDX-License-Identifier: GPL-3.0-or-later
[CmdletBinding()]
param(
    [ValidatePattern('^\d+\.\d+\.\d+$')][string]$Version = '1.4.0',
    [string]$MsysRoot = $env:MSYS2_ROOT,
    [string]$BootstrapPython = 'python'
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows -or [Runtime.InteropServices.RuntimeInformation]::OSArchitecture -ne 'X64') {
    throw 'Build requires native Windows x64 and PowerShell 7; WSL/cross-build unsupported.'
}
$Root = (Resolve-Path "$PSScriptRoot/../..").Path
$Build = Join-Path $Root 'build/windows'
$Stage = [IO.Path]::GetFullPath((Join-Path $Build 'stage'))
$Dist = Join-Path $Root 'dist'
$OldPath = $env:PATH
$OldMsystem = $env:MSYSTEM
$OldLocalAppData = $env:LOCALAPPDATA
$InnoInstalled = $false
$StageOwned = $false
. "$PSScriptRoot/ownership.ps1"
function Run([string]$Exe, [string[]]$Arguments) {
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "$Exe exited $LASTEXITCODE" }
}
function Wait-Installer([string]$Exe, [string[]]$Arguments) {
    $p = Start-Process -FilePath $Exe -ArgumentList $Arguments -PassThru
    if (-not $p.WaitForExit(180000)) { $p.Kill($true); throw "Installer timeout: $Exe" }
    if ($p.ExitCode -ne 0) { throw "Installer failed ($($p.ExitCode)): $Exe" }
}
Push-Location $Root
try {
    foreach ($inputFile in @('windows/engine/CMakeLists.txt', 'windows/gui/main.py')) {
        if (-not (Test-Path $inputFile)) { throw "Integration input absent: $inputFile" }
    }
    if (-not $MsysRoot -or -not (Test-Path "$MsysRoot/ucrt64/bin/g++.exe")) {
        throw 'Supply -MsysRoot / MSYS2_ROOT pointing to an existing signed-package UCRT64 toolchain.'
    }
    $MsysRoot = (Resolve-Path $MsysRoot).Path
    foreach ($tool in @('cmake.exe','ninja.exe','objdump.exe')) {
        if (-not (Test-Path "$MsysRoot/ucrt64/bin/$tool")) { throw "Missing UCRT64 tool: $tool" }
    }
    # No broad recursive deletion: a new output tree is mandatory.
    foreach ($output in @('stage','engine','rnnoise','venv','inno','deps/rnnoise')) {
        if (Test-Path "$Build/$output") { throw "Output already exists: build/windows/$output; choose a fresh checkout/build tree." }
    }
    New-Item -ItemType Directory -Force $Build, $Dist | Out-Null
    Run $BootstrapPython @("$PSScriptRoot/dependencies.py", 'prepare')
    # Use the explicitly provisioned official CPython, never repair/uninstall an
    # existing user's same-version Python registration. Only venv is written.
    $Python = (& $BootstrapPython -c 'import sys; print(sys.executable)').Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve CPython bootstrap' }
    $PythonHome = Split-Path $Python
    Run $Python @('-c', "import sys,struct,tkinter; assert sys.version_info[:3]==(3,12,10); assert struct.calcsize('P')==8; r=tkinter.Tk(); r.withdraw(); print(r.tk.call('info','patchlevel')); r.destroy()")
    $TkInfo = (& $Python -c "import json,tkinter; r=tkinter.Tk(); r.withdraw(); print(json.dumps({'tcl':r.tk.call('info','patchlevel'),'tk':r.tk.call('package','require','Tk')})); r.destroy()" | ConvertFrom-Json)
    if ($LASTEXITCODE -ne 0) { throw 'Cannot inspect Tcl/Tk runtime' }
    Run $Python @('-m','venv',"$Build/venv")
    $VenvPython = "$Build/venv/Scripts/python.exe"
    Run $VenvPython @('-m','pip','install','--no-index','--find-links',"$Build/downloads",
        '--only-binary=:all:','--require-hashes','-r',"$PSScriptRoot/requirements-build.txt")
    $env:MSYSTEM = 'UCRT64'
    $env:PATH = "$MsysRoot/ucrt64/bin;$MsysRoot/usr/bin;$OldPath"
    # No -c/interpolated shell program: checkout paths are ordinary argv, even
    # with spaces, apostrophes, dollar signs or command-substitution characters.
    $UnixRoot = (& "$MsysRoot/usr/bin/cygpath.exe" -u $Root).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Cannot convert checkout path for MSYS2' }
    Run "$MsysRoot/usr/bin/bash.exe" @('--noprofile','--norc', "$UnixRoot/packaging/windows/build-rnnoise.sh")
    $Cmake = "$MsysRoot/ucrt64/bin/cmake.exe"
    Run $Cmake @('-S', "$Root/windows/engine", '-B', "$Build/engine", '-G', 'Ninja',
        '-DCMAKE_BUILD_TYPE=Release','-DBUILD_TESTING=ON',
        '-DCMAKE_C_COMPILER=gcc','-DCMAKE_CXX_COMPILER=g++',
        "-DRNNOISE_ROOT=$Build/rnnoise", "-DNLOHMANN_JSON_INCLUDE_DIR=$Build/deps/include",
        "-DNVCLEAN_VERSION=$Version")
    Run $Cmake @('--build', "$Build/engine", '--parallel','2')
    $Engines = @(Get-ChildItem "$Build/engine" -Recurse -Filter 'nvclean-engine.exe' -File)
    if ($Engines.Count -ne 1) { throw 'Expected exactly one nvclean-engine.exe from CMake' }
    # Populate the built consumer's native/ and transitive runtime BEFORE CTest
    # invokes its real RNNoise fixture. CMake consumes RNNOISE_ROOT/native too.
    Run $Python @("$PSScriptRoot/stage.py", '--engine-directory',$Engines[0].DirectoryName,
        '--rnnoise-root',"$Build/rnnoise",'--msys',$MsysRoot)
    Run "$MsysRoot/ucrt64/bin/ctest.exe" @('--test-dir', "$Build/engine", '--output-on-failure', '--no-tests=error')
    Run $VenvPython @('-m','PyInstaller','--noconfirm','--clean','--noupx','--onedir','--windowed',
        '--name','nvclean-app','--paths',"$Root/windows/gui", '--distpath',"$Build/frozen",
        '--workpath',"$Build/pyinstaller", '--specpath',"$Build", "$Root/windows/gui/main.py")
    New-Item -ItemType Directory $Stage | Out-Null
    # New-Item is non-Force and must succeed before cleanup may inspect stage.
    $StageOwned = $true
    Copy-Item "$Build/frozen/nvclean-app/*" $Stage -Recurse
    Copy-Item $Engines[0].FullName "$Stage/nvclean-engine.exe"
    New-Item -ItemType Directory "$Stage/native" | Out-Null
    Copy-Item "$Build/rnnoise/native/rnnoise.dll" "$Stage/native/rnnoise.dll"
    # Inspect PE imports, recursively copy only UCRT64 runtime dependencies.
    # Engine imports must sit next to the engine (Windows loader before main),
    # RNNoise-only dependencies are loaded from native/ by the engine.
    Run $Python @("$PSScriptRoot/stage.py", '--stage', $Stage, '--msys', $MsysRoot)
    Run $Python @("$PSScriptRoot/dependencies.py", 'licenses', '--stage',$Stage,
        '--python-home',$PythonHome,'--msys',$MsysRoot)
    $Manifest = @{
        version = $Version; protocol = 1; signed = $false; audio_tested = $false
        commit = (& git rev-parse HEAD).Trim(); dirty = [bool](& git status --porcelain)
        runner_image = $env:ImageVersion; python = (& $Python --version)
        packages = @(& "$MsysRoot/usr/bin/bash.exe" -lc 'pacman -Q')
        gcc = @(& "$MsysRoot/ucrt64/bin/g++.exe" --version)
        cmake = @(& $Cmake --version)
        python_packages = @(& $VenvPython -m pip freeze)
        tcl_tk = $TkInfo
        staged_sha256 = @(Get-ChildItem $Stage -Recurse -File | ForEach-Object {
            @{ path = [IO.Path]::GetRelativePath($Stage, $_.FullName); sha256 = (Get-FileHash $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() }
        })
    }
    $Manifest | ConvertTo-Json -Depth 5 | Set-Content "$Build/build-manifest.json" -Encoding utf8
    # Isolate tests from actual user preferences; no start command is issued.
    $env:LOCALAPPDATA = "$Build/test-user"
    New-Item -ItemType Directory -Force $env:LOCALAPPDATA | Out-Null
    Run $Python @("$PSScriptRoot/check-runtime.py", '--stage',$Stage)
    Run $Python @("$PSScriptRoot/source.py", '--stage',$Stage,'--version',$Version)
    # Install compiler locally only, uninstall in finally. Never installs drivers.
    if (Test-Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Inno Setup 6_is1') {
        throw 'Existing per-user Inno Setup 6 registration: use a clean build account/runner.'
    }
    $InnoInstalled = $true # finally also attempts cleanup after a partial install
    Wait-Installer "$Build/downloads/innosetup.exe" @('/VERYSILENT','/SUPPRESSMSGBOXES',
        '/NORESTART','/CURRENTUSER',"/DIR=`"$Build/inno`"", '/NOICONS', "/LOG=`"$Build/inno-install.log`"")
    Run "$Build/inno/ISCC.exe" @("/DAppVersion=$Version", "/DStageDir=$Stage",
        "/DDistDir=$Dist", "$PSScriptRoot/nvclean.iss")
    $Names = @("nvclean-$Version-windows-x64-setup.exe", "nvclean-$Version-windows-x64-source.zip")
    $Lines = foreach ($Name in $Names) {
        if (-not (Test-Path "$Dist/$Name")) { throw "Artifact missing: $Name" }
        "$((Get-FileHash "$Dist/$Name" -Algorithm SHA256).Hash.ToLowerInvariant())  $Name"
    }
    $Lines | Set-Content "$Dist/nvclean-$Version-windows-x64-SHA256SUMS.txt" -Encoding ascii
} finally {
    # A refused preflight owns NOTHING, including an existing stage's processes.
    # Only exact app EXEs in the newly-created stage are eligible, not a prefix.
    $Orphans = @(Get-OwnedStageProcesses -StageOwned $StageOwned -Stage $Stage)
    foreach ($Orphan in $Orphans) { Stop-Process -Id $Orphan.ProcessId -Force -ErrorAction SilentlyContinue }
    $env:PATH = $OldPath
    $env:MSYSTEM = $OldMsystem
    $env:LOCALAPPDATA = $OldLocalAppData
    # Registered per-user build tools are uninstalled, not left behind on a PC.
    try {
        if ($InnoInstalled -and (Test-Path "$Build/inno/unins000.exe")) {
            Wait-Installer "$Build/inno/unins000.exe" @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART')
        }
    } finally { Pop-Location }
    if ($Orphans.Count) { throw 'Build left an application process; cleaned up, but lifecycle test failed.' }
}
