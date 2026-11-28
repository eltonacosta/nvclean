# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic negative gate probes. These do not prove Windows/native DSP runs."""
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PACKAGING = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('runtime_gate', PACKAGING / 'check-runtime.py')
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)


class RuntimeGate(unittest.TestCase):
    def report(self):
        return dict(ok=True, audio_captured=False, dll_executed=True,
                    dry_delay_samples=960, alignment_correlation=0.8,
                    frame_samples=480, rate_hz=48000)

    def test_selftest_rejects_boolean_only_report(self):
        with self.assertRaises(ValueError):
            gate.validate_self_test({'ok': True})

    def test_selftest_requires_every_native_metric(self):
        fixture = self.report()
        gate.validate_self_test(fixture)
        for key in fixture:
            bad = fixture.copy()
            del bad[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.validate_self_test(bad)

    def test_selftest_rejects_bad_numeric_assertions(self):
        for key, value in [('alignment_correlation',0.44),('alignment_correlation',float('nan')),
                           ('alignment_correlation',float('inf')),('dry_delay_samples',True),
                           ('dry_delay_samples',1921),('frame_samples',True),('rate_hz',44100),
                           ('audio_captured',True),('dll_executed',False)]:
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                gate.validate_self_test(dict(self.report(), **{key:value}))

    def test_report_strict_json(self):
        for text in ['{"ok":true,"ok":false}', '{"metric":NaN}', '{"metric":Infinity}']:
            with self.subTest(text=text), self.assertRaises(ValueError):
                gate.report_loads(text)

    def test_preexisting_stage_has_no_cleanup_ownership(self):
        # Static regression covers order on this non-Windows host. The native
        # ownership.Tests.ps1 additionally mocks CIM and checks no enumeration.
        script = (PACKAGING / 'build.ps1').read_text()
        self.assertIn('$StageOwned = $false', script)
        self.assertLess(script.index('New-Item -ItemType Directory $Stage'), script.index('$StageOwned = $true'))
        helper = (PACKAGING / 'ownership.ps1').read_text()
        self.assertLess(helper.index('if (-not $StageOwned) { return }'), helper.index('Get-CimInstance'))
        self.assertNotIn('StartsWith', helper)
        self.assertIn('Get-OwnedStageProcesses -StageOwned $StageOwned', script)

    @unittest.skipIf(os.name == 'nt', 'POSIX argv probe; Windows ownership test runs separately')
    def test_bash_script_path_is_argv_not_code(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "O'Neil project $(touch SHOULD_NOT_EXIST)"
            root.mkdir()
            script = root / 'fixture.sh'
            script.write_text('printf "%s" "$1"\n')
            result = subprocess.run(['bash','--noprofile','--norc',str(script),'argument with spaces'],
                                    cwd=directory,check=True,capture_output=True,text=True)
            self.assertEqual(result.stdout,'argument with spaces')
            self.assertFalse((Path(directory) / 'SHOULD_NOT_EXIST').exists())
        build = (PACKAGING / 'build.ps1').read_text()
        self.assertIn("@('--noprofile','--norc',",build)
        self.assertNotIn('"bash \'$UnixRoot',build)


class IntegratedDoctorGate(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = Path(os.environ.get('NVCLEAN_CONTRACT_DIR', str(gate.CONTRACT)))
        if not directory.is_dir():
            raise unittest.SkipTest('Reviewed contract not integrated; rerun with NVCLEAN_CONTRACT_DIR')
        cls.validator = gate.contract_validator(directory)
        samples = [gate.report_loads(line) for line in (directory / 'examples/valid.ndjson').read_text().splitlines()]
        # Example id12 is a doctor with an idle synthetic state. No real devices.
        doctor = next(v['result'] for v in samples if v.get('id') == 12 and v.get('ok') is True)
        cls.good = copy.deepcopy(doctor)
        cls.good['checks'] = [dict(name=name,severity='info',ok=True,code='OK',detail='EXAMPLE synthetic fixture')
                              for name in ('build-target','rnnoise-offline','microphone-metadata','config')]
        cls.good['checks'] += [dict(name='vb-cable',severity='error',ok=False,code='E_CABLE_MISSING',detail='EXAMPLE missing cable')]
        cls.good['checks'] += [dict(name=name,severity='warning',ok=False,code='NOT_TESTED',detail='EXAMPLE not exercised')
                               for name in ('streams','end-to-end')]
        cls.good['ok'] = False

    def test_complete_synthetic_report(self):
        gate.validate_doctor(self.good,self.validator)

    def test_rejects_partial_doctor_and_every_missing_field(self):
        bad_reports = [{'ok':False,'checks':[dict(name='vb-cable',severity='error',ok=False,code='E_CABLE_MISSING',detail='fixture')]}]
        for key in self.good:
            bad = copy.deepcopy(self.good)
            del bad[key]
            bad_reports.append(bad)
        for bad in bad_reports:
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                gate.validate_doctor(bad,self.validator)
        for key in self.good['state']:
            bad = copy.deepcopy(self.good)
            del bad['state'][key]
            with self.subTest(state_key=key), self.assertRaises(ValueError):
                gate.validate_doctor(bad,self.validator)

    def test_rejects_false_health_and_bad_invariants(self):
        for key,value in [('phase','running'),('available',True),('enabled',True),('source_connected',True),('warnings',['not an object'])]:
            bad = copy.deepcopy(self.good)
            bad['state'][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.validate_doctor(bad,self.validator)
        bad = copy.deepcopy(self.good)
        bad['ok'] = True
        with self.assertRaises(ValueError):
            gate.validate_doctor(bad,self.validator)


if __name__ == '__main__':
    unittest.main()
