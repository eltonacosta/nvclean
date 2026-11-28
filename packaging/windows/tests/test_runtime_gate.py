# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic negative gate probes. These do not prove Windows/native DSP runs."""
import copy
import hashlib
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
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.stage = Path(self.directory.name)
        (self.stage / 'native').mkdir()
        self.dll = self.stage / 'native/rnnoise.dll'
        self.dll.write_bytes(b'EXAMPLE synthetic DLL bytes, not executable')

    def report(self):
        report = dict(report_version=1,kind='rnnoise-real-offline',ok=True,engine_version='EXAMPLE',audio_captured=False,
                    hash_encoding='SHA256 of IEEE754 float32 little-endian bytes (fixtures); raw DLL file bytes (DLL)',
                    dll=dict(loaded=True,path=str(self.dll.resolve()),sha256=hashlib.sha256(self.dll.read_bytes()).hexdigest(),
                             abi='cdecl',model='builtin-default',exports=['rnnoise_get_frame_size','rnnoise_create','rnnoise_process_frame','rnnoise_destroy']),
                    processing=dict(rate_hz=48000,frame_samples=480,channels=[1,2],dry_delay_samples=960),
                    alignment=dict(measured=True,delay_samples=960,correlation=0.8,search_max_samples=1920,
                                   fixture_id='voiced-marker-v2',reference_filter='rnnoise-v0.2-highpass',
                                   peak_exclusion_samples=8,distant_correlation=0.7,distant_margin=0.1,adjacent_margin=0.001),
                    tests=[dict(name=name,passed=True,samples=38400 if name=='alignment-real' else 15360,
                                channels=2 if 'stereo' in name else 1,output_channels=1 if name=='alignment-real' else 2,
                                input_sha256='1'*64,output_sha256='2'*64,finite=True,max_abs_error=0.0,
                                peak=0.2,rms=0.1,detail='EXAMPLE synthetic assertion, not native evidence',reference_sha256='3'*64,tolerance=1e-6)
                           for name in ('alignment-real','bypass-mono-replica','bypass-stereo','wet-scale-mono','wet-scale-stereo')])
        for key in ('max_abs_error','reference_sha256','tolerance'):
            del report['tests'][0][key]
        return report

    def test_selftest_rejects_boolean_only_report(self):
        with self.assertRaises(ValueError):
            gate.validate_self_test({'ok': True}, self.stage)

    def test_selftest_requires_every_native_metric(self):
        fixture = self.report()
        gate.validate_self_test(fixture,self.stage)
        for key in fixture:
            bad = fixture.copy()
            del bad[key]
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.validate_self_test(bad,self.stage)
        for section in ('dll','processing','alignment'):
            for key in fixture[section]:
                bad = copy.deepcopy(fixture)
                del bad[section][key]
                with self.subTest(section=section,key=key), self.assertRaises(ValueError):
                    gate.validate_self_test(bad,self.stage)
        for key in fixture['tests'][0]:
            bad = copy.deepcopy(fixture)
            del bad['tests'][0][key]
            with self.subTest(test_key=key), self.assertRaises(ValueError):
                gate.validate_self_test(bad,self.stage)

    def test_selftest_rejects_bad_numeric_assertions(self):
        mutations = [('alignment','correlation',0.44),('alignment','correlation',float('nan')),
                     ('alignment','correlation',float('inf')),('alignment','delay_samples',True),
                     ('alignment','delay_samples',1921),('processing','frame_samples',True),
                     ('processing','rate_hz',44100),('dll','loaded',False),('dll','sha256','0'*64),
                     ('dll','path','relative/rnnoise.dll'),('dll','abi','stdcall')]
        for section,key,value in mutations:
            bad = self.report()
            bad[section][key] = value
            with self.subTest(section=section,key=key,value=value), self.assertRaises(ValueError):
                gate.validate_self_test(bad,self.stage)

    def test_alignment_rejects_legacy_report(self):
        report = self.report()
        report['alignment'] = dict(measured=True,delay_samples=960,correlation=0.8,search_max_samples=1920)
        with self.assertRaises(ValueError):
            gate.validate_self_test(report,self.stage)

    def test_alignment_requires_v2_identity_and_peak_exclusion(self):
        for key,value in [('fixture_id','filtered-noise-v1'),('fixture_id',None),
                          ('reference_filter','none'),('reference_filter',None),
                          ('peak_exclusion_samples',7),('peak_exclusion_samples',9),
                          ('peak_exclusion_samples',8.0),('peak_exclusion_samples',True),
                          ('peak_exclusion_samples','8')]:
            report = self.report()
            report['alignment'][key] = value
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                gate.validate_self_test(report,self.stage)

    def test_alignment_metrics_reject_nonfinite_and_non_numeric_values(self):
        for key in ('correlation','distant_correlation','distant_margin','adjacent_margin'):
            for value in (float('nan'),float('inf'),float('-inf'),True,None,'0.8'):
                report = self.report()
                report['alignment'][key] = value
                with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                    gate.validate_self_test(report,self.stage)

    def test_alignment_rejects_weak_or_inconsistent_peaks(self):
        for changes in [dict(correlation=0.64,distant_correlation=0.54),
                        dict(correlation=1.000001,distant_correlation=0.900001),
                        dict(distant_margin=0.049999,distant_correlation=0.750001),
                        dict(adjacent_margin=0.00009999),dict(adjacent_margin=-1),
                        dict(distant_margin=0.2),dict(distant_correlation=0.6),
                        dict(distant_margin=0.1 + 2e-9),dict(distant_margin=0.1 - 2e-9)]:
            report = self.report()
            report['alignment'].update(changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                gate.validate_self_test(report,self.stage)

    def test_alignment_accepts_v2_thresholds_and_roundoff(self):
        for changes in [dict(correlation=0.65,distant_correlation=0.60,distant_margin=0.05,adjacent_margin=0.0001),
                        dict(distant_margin=0.1 + 5e-10),dict(distant_margin=0.1 - 5e-10)]:
            report = self.report()
            report['alignment'].update(changes)
            with self.subTest(changes=changes):
                gate.validate_self_test(report,self.stage)

    def test_native_fixtures_missing_zero_samples_and_invalid_hashes_fail(self):
        for key,value in [('samples',0),('samples',True),('input_sha256','bad'),('output_sha256','xyz'*22),
                          ('peak',float('inf')),('rms',float('nan')),('max_abs_error',-1),
                          ('passed',False),('finite',False)]:
            bad = self.report()
            bad['tests'][0][key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                gate.validate_self_test(bad,self.stage)
        bad = self.report()
        bad['tests'].pop()
        with self.assertRaises(ValueError):
            gate.validate_self_test(bad,self.stage)

    def test_different_dll_path_and_changed_staged_bytes_fail(self):
        report = self.report()
        other = self.stage / 'elsewhere.dll'
        other.write_bytes(self.dll.read_bytes())
        report['dll']['path'] = str(other)
        with self.assertRaises(ValueError):
            gate.validate_self_test(report,self.stage)

    def test_exact_native_reference_tolerances_and_energy(self):
        for key,value in [('max_abs_error',1.0001e-6),('tolerance',1e-3),('reference_sha256','invalid'),
                          ('peak',1.01),('rms',0),('rms',1e-8),('samples',1),('output_channels',1)]:
            report = self.report()
            report['tests'][1][key] = value
            with self.subTest(key=key,value=value), self.assertRaises(ValueError):
                gate.validate_self_test(report,self.stage)
        report = self.report()
        self.dll.write_bytes(b'EXAMPLE tampered bytes')
        with self.assertRaises(ValueError):
            gate.validate_self_test(report,self.stage)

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

    def test_warning_codes_unique_even_with_different_messages(self):
        codes = self.validator['SCHEMA']['$defs']['warning']['properties']['code']['enum']
        for code in codes:
            good = copy.deepcopy(self.good)
            good['state']['warnings'] = [dict(code=code,message='EXAMPLE first warning')]
            gate.validate_doctor(good,self.validator)
            for message in ('EXAMPLE first warning','EXAMPLE different warning'):
                bad = copy.deepcopy(good)
                bad['state']['warnings'].append(dict(code=code,message=message))
                with self.subTest(code=code,message=message), self.assertRaises(ValueError):
                    gate.validate_doctor(bad,self.validator)


if __name__ == '__main__':
    unittest.main()
