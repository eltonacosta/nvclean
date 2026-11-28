# SPDX-License-Identifier: GPL-3.0-or-later
# Standalone native PowerShell test, no Pester installation or real process kill.
$ErrorActionPreference = 'Stop'
. "$PSScriptRoot/../ownership.ps1"
$script:Enumerations = 0
function Get-CimInstance {
    param($ClassName)
    $script:Enumerations++
    @(
        [pscustomobject]@{ ProcessId=100; ExecutablePath='C:\fixture\stage\nvclean-engine.exe' },
        [pscustomobject]@{ ProcessId=101; ExecutablePath='C:\fixture\stage\unrelated.exe' },
        [pscustomobject]@{ ProcessId=102; ExecutablePath='C:\fixture\stage-other\nvclean-app.exe' }
    )
}
# Preflight refuses a pre-existing stage: do not even enumerate, let alone kill.
$NotOurs = @(Get-OwnedStageProcesses -StageOwned $false -Stage 'C:\fixture\stage')
if ($NotOurs.Count -ne 0 -or $script:Enumerations -ne 0) { throw 'D01: existing stage was inspected' }
$Ours = @(Get-OwnedStageProcesses -StageOwned $true -Stage 'C:\fixture\stage')
if ($Ours.Count -ne 1 -or $Ours[0].ProcessId -ne 100) { throw 'Cleanup escaped exact owned application paths' }
Write-Output 'D01 ownership negatives passed; no process was terminated.'
