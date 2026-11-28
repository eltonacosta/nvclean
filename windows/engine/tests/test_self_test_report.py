"""Validator tests with explicitly fictional reports, NOT real DSP evidence."""
import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from validate_self_test_report import strict_load, validate


class ReportGateTests(unittest.TestCase):
    def test_fictional_structure_and_negative_mutations(self):
        with tempfile.TemporaryDirectory(prefix="nvclean-report-schema-fixture-") as temp:
            dll = Path(temp) / "rnnoise.dll"
            dll.write_bytes(b"FICTIONAL TEST DATA, NOT A DLL")
            checksum = hashlib.sha256(dll.read_bytes()).hexdigest()
            report = dict(report_version=1, kind="rnnoise-real-offline", ok=True,
                          engine_version="fixture", audio_captured=False,
                          dll=dict(loaded=True, path=str(dll.resolve()), sha256=checksum,
                                   abi="cdecl", model="builtin-default", exports=["rnnoise_get_frame_size", "rnnoise_create", "rnnoise_process_frame", "rnnoise_destroy"]),
                          processing=dict(rate_hz=48000, frame_samples=480, channels=[1, 2], dry_delay_samples=960),
                          alignment=dict(measured=True, delay_samples=960, correlation=.8, search_max_samples=1920,
                                         fixture_id="voiced-marker-v2", reference_filter="rnnoise-v0.2-highpass",
                                         peak_exclusion_samples=8, distant_correlation=.7, distant_margin=.1, adjacent_margin=.001), tests=[])
            for name in ("alignment-real", "bypass-mono-replica", "bypass-stereo", "wet-scale-mono", "wet-scale-stereo"):
                report["tests"].append(dict(name=name, passed=True, finite=True,
                    samples=38400 if name == "alignment-real" else 15360, channels=2 if name.endswith("stereo") else 1,
                    output_channels=1 if name == "alignment-real" else 2,
                    input_sha256="a" * 64, output_sha256="b" * 64, reference_sha256="c" * 64,
                    peak=.1, rms=.05, max_abs_error=0, tolerance=.000001, detail="fictional validator unit fixture"))
            self.assertTrue(validate(report, dll))  # Structure only; not a real self-test.
            negatives = [dict(ok=True)]
            for path, value in [(('dll', 'loaded'), False), (('dll', 'sha256'), '0'*64),
                                (('alignment', 'measured'), False), (('alignment', 'correlation'), .1),
                                (('processing', 'rate_hz'), 44100), (('processing', 'dry_delay_samples'), 480),
                                (('alignment', 'distant_margin'), .001), (('alignment', 'adjacent_margin'), 0),
                                (('alignment', 'fixture_id'), 'filtered-noise-v1')]:
                bad = copy.deepcopy(report)
                bad[path[0]][path[1]] = value
                negatives.append(bad)
            for change in ('omit', 'fail', 'nan', 'wrong_scale', 'no_hash', 'silent', 'tiny_rms'):
                bad = copy.deepcopy(report)
                if change == 'omit':
                    bad['tests'].pop()
                elif change == 'fail':
                    bad['tests'][1]['passed'] = False
                elif change == 'nan':
                    bad['tests'][1]['max_abs_error'] = float('nan')
                elif change == 'wrong_scale':
                    bad['tests'][1]['max_abs_error'] = .1
                elif change == 'silent':
                    bad['tests'][1]['rms'] = 0
                elif change == 'tiny_rms':
                    bad['tests'][1]['rms'] = 1e-8
                else:
                    del bad['tests'][1]['reference_sha256']
                negatives.append(bad)
            for bad in negatives:
                with self.assertRaises((ValueError, KeyError, TypeError)):
                    validate(bad, dll)

    def test_strict_json(self):
        for text in ('{"ok":true,"ok":true}', '{"x":NaN}', '{"x":Infinity}'):
            with self.assertRaises(ValueError):
                strict_load(text)


if __name__ == '__main__':
    unittest.main()
