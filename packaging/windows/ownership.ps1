# SPDX-License-Identifier: GPL-3.0-or-later
function Get-OwnedStageProcesses {
    param([bool]$StageOwned, [string]$Stage)
    # Must be before any enumeration: an existing output was not created by us.
    if (-not $StageOwned) { return }
    $ExactPaths = @(
        [IO.Path]::GetFullPath((Join-Path $Stage 'nvclean-engine.exe')),
        [IO.Path]::GetFullPath((Join-Path $Stage 'nvclean-app.exe'))
    )
    Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -and (
            [string]::Equals($_.ExecutablePath, $ExactPaths[0], [StringComparison]::OrdinalIgnoreCase) -or
            [string]::Equals($_.ExecutablePath, $ExactPaths[1], [StringComparison]::OrdinalIgnoreCase)
        )
    }
}
