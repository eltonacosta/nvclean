# SPDX-License-Identifier: GPL-3.0-or-later
"""Static cleanup regressions; native installer behavior requires Windows CI."""
from pathlib import Path
import unittest


SCRIPT = (Path(__file__).resolve().parents[1] / 'smoke-test.ps1').read_text()
BODY, CLEANUP = SCRIPT.split('    Write-Output \'Installer, upgrade, Tcl/Tk GUI, offline checks and uninstall passed; audio NOT TESTED.\'', 1)
UNINSTALL = 'Invoke-TestProcess "$InstallDir/unins000.exe"'


class SmokeCleanup(unittest.TestCase):
    def test_success_recorded_only_after_strict_uninstall(self):
        self.assertIn('$UninstallSucceeded = $false', BODY)
        self.assertEqual(BODY.count('$UninstallSucceeded = $true'), 1)
        self.assertLess(BODY.index(UNINSTALL), BODY.index('$UninstallSucceeded = $true'))
        self.assertLess(BODY.index('$UninstallSucceeded = $true'), BODY.index("throw 'App survived uninstall'"))
        # Nonzero in the test body must still throw, never become a warning.
        self.assertIn('if ($p.ExitCode -ne $Expected) { throw', BODY)
        self.assertNotIn('catch {', BODY)
        self.assertIn("throw 'Preferences changed/removed during install-test-uninstall'", BODY)
        self.assertIn("throw 'Test left a child process running'", BODY)

    def test_finally_skips_completed_uninstall_and_only_warns_on_fallback_failure(self):
        self.assertEqual(CLEANUP.count(UNINSTALL), 1)
        self.assertIn('if (-not $UninstallSucceeded -and (Test-Path "$InstallDir/unins000.exe")) {', CLEANUP)
        self.assertLess(CLEANUP.index('-not $UninstallSucceeded'), CLEANUP.index(UNINSTALL))
        self.assertLess(CLEANUP.index(UNINSTALL), CLEANUP.index('} catch {'))
        self.assertIn('Write-Warning "Smoke-test cleanup uninstall failed: $_"', CLEANUP)
        self.assertNotIn('throw ', CLEANUP)

    def test_cleanup_still_restores_environment_and_retains_evidence(self):
        self.assertIn('$env:LOCALAPPDATA = $SavedLocal', CLEANUP)
        self.assertIn('$env:PATH = $SavedPath', CLEANUP)
        self.assertIn('Write-Output "Smoke-test evidence retained in $TestRoot"', CLEANUP)
        self.assertLess(CLEANUP.index('} catch {'), CLEANUP.rindex('} finally {'))


if __name__ == '__main__':
    unittest.main()
