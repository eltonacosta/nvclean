#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline native/package checks. Never starts an audio stream."""
import argparse
import json
import hashlib
import math
import os
from pathlib import Path
import subprocess
import sys
import runpy
import re

CONTRACT = Path(__file__).resolve().parents[2] / 'windows/contracts'
CONTRACT_HASHES = {
    'protocol-v1.schema.json': 'aab13bcd24de5b6772fc7b59f874f57a1d7e1bd5a8255a3f8f805a9f9215d056',
    'validate_examples.py': '9ad4c6d9cdf0eec634eba80ee59a914d17ad2f5b4ad113a1503d31ebc1ff5b14',
}


def invalid_constant(value):
    raise ValueError(f"Nonfinite JSON value: {value}")


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'Duplicate JSON key: {key}')
        result[key] = value
    return result


def report_loads(text):
    if len(text.rstrip('\r\n').encode('utf-8')) > 65536:
        raise ValueError('Report exceeds wire bound')
    return json.loads(text, parse_constant=invalid_constant, object_pairs_hook=unique_pairs)


def contract_validator(directory=CONTRACT):
    # Use the integrated, reviewed contract; never a weaker private schema.
    for name, expected in CONTRACT_HASHES.items():
        path = directory / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise ValueError(f'Missing/changed reviewed contract input: {name}; review before updating pin')
    validator = runpy.run_path(str(directory / 'validate_examples.py'))
    validator['inspect_schema'](validator['SCHEMA'])
    return validator


def fields(value, required):
    if not isinstance(value, dict) or set(value) != set(required.split()):
        raise ValueError('Incomplete or unknown native report fields')


def number(value, minimum, maximum):
    if type(value) not in (int, float) or not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError('Invalid/nonfinite native metric')


def sha256_value(value):
    if not isinstance(value, str) or re.fullmatch(r'[0-9a-f]{64}', value) is None:
        raise ValueError('Invalid SHA256 metric')


def validate_self_test(report, stage):
    # Backend caad0070 report v1, voiced-marker-v2 alignment. Synthetic reports are
    # probes only, never proof that native DSP ran on this host.
    fields(report, 'report_version kind ok engine_version audio_captured hash_encoding dll processing tests alignment')
    if report['hash_encoding'] != 'SHA256 of IEEE754 float32 little-endian bytes (fixtures); raw DLL file bytes (DLL)':
        raise ValueError('Unexpected native fixture hash encoding')
    if type(report['report_version']) is not int or report['report_version'] != 1 or report['kind'] != 'rnnoise-real-offline':
        raise ValueError('Unknown native self-test version/kind')
    if report['ok'] is not True or report['audio_captured'] is not False:
        raise ValueError('Native offline fixture did not succeed without capture')
    if not isinstance(report['engine_version'], str) or not report['engine_version'].strip():
        raise ValueError('Missing native engine version')
    dll = report['dll']
    fields(dll, 'loaded path sha256 abi model exports')
    if dll['loaded'] is not True or dll['abi'] != 'cdecl' or dll['model'] != 'builtin-default':
        raise ValueError('Invalid loaded RNNoise ABI/model')
    sha256_value(dll['sha256'])
    expected = (stage / 'native/rnnoise.dll').resolve(strict=True)
    if not isinstance(dll['path'], str) or not Path(dll['path']).is_absolute():
        raise ValueError('DLL path must be absolute')
    actual = Path(dll['path']).resolve(strict=True)
    if not actual.samefile(expected) or (stage / 'native/rnnoise.dll').is_symlink():
        raise ValueError('Report DLL is not the exact staged RNNoise DLL')
    with expected.open('rb') as stream:
        expected_hash = hashlib.file_digest(stream, 'sha256').hexdigest()
    if dll['sha256'] != expected_hash:
        raise ValueError('Reported DLL hash differs from staged bytes')
    exports = ['rnnoise_get_frame_size','rnnoise_create','rnnoise_process_frame','rnnoise_destroy']
    if not isinstance(dll['exports'], list) or len(dll['exports']) != 4 or set(dll['exports']) != set(exports):
        raise ValueError('Missing/duplicate RNNoise ABI exports')
    processing = report['processing']
    fields(processing, 'rate_hz frame_samples channels dry_delay_samples')
    for name, value in [('rate_hz',48000), ('frame_samples',480)]:
        if type(processing[name]) is not int or processing[name] != value:
            raise ValueError('Wrong native processing rate/frame')
    if processing['channels'] != [1,2] or any(type(x) is not int for x in processing['channels']):
        raise ValueError('Mono and stereo tests required')
    alignment = report['alignment']
    fields(alignment, 'measured delay_samples correlation search_max_samples fixture_id reference_filter peak_exclusion_samples distant_correlation distant_margin adjacent_margin')
    if alignment['measured'] is not True or type(alignment['search_max_samples']) is not int or alignment['search_max_samples'] != 1920:
        raise ValueError('Alignment was not measured over agreed search range')
    delay = alignment['delay_samples']
    if type(delay) is not int or not 0 <= delay <= 1920 or type(processing['dry_delay_samples']) is not int or processing['dry_delay_samples'] != delay:
        raise ValueError('Inconsistent measured dry delay')
    number(alignment['correlation'], 0.65, 1.0000001)
    if alignment['fixture_id'] != 'voiced-marker-v2' or alignment['reference_filter'] != 'rnnoise-v0.2-highpass':
        raise ValueError('Versioned native alignment fixture/reference required')
    if type(alignment['peak_exclusion_samples']) is not int or alignment['peak_exclusion_samples'] != 8:
        raise ValueError('Wrong native alignment peak exclusion')
    number(alignment['distant_correlation'], -sys.float_info.max, sys.float_info.max)
    number(alignment['distant_margin'], 0.05, sys.float_info.max)
    number(alignment['adjacent_margin'], 0.0001, sys.float_info.max)
    if abs(alignment['correlation'] - alignment['distant_correlation'] - alignment['distant_margin']) >= 1e-9:
        raise ValueError('Inconsistent native distant-peak margin')
    required_tests = {'alignment-real','bypass-mono-replica','bypass-stereo','wet-scale-mono','wet-scale-stereo'}
    tests = report['tests']
    if not isinstance(tests, list) or len(tests) != len(required_tests):
        raise ValueError('Missing/extra native DSP fixtures')
    names = set()
    for test in tests:
        if not isinstance(test, dict):
            raise ValueError('Native fixture must be an object')
        base = 'name passed samples channels output_channels input_sha256 output_sha256 finite peak rms detail'
        fields(test, base if test.get('name') == 'alignment-real' else base + ' reference_sha256 max_abs_error tolerance')
        if not isinstance(test['name'], str) or test['name'] not in required_tests or test['name'] in names:
            raise ValueError('Missing/duplicate native test name')
        names.add(test['name'])
        if test['passed'] is not True or test['finite'] is not True:
            raise ValueError('Native DSP assertion failed')
        alignment_test = test['name'] == 'alignment-real'
        if type(test['samples']) is not int or test['samples'] != (38400 if alignment_test else 15360):
            raise ValueError('Wrong native fixture sample count')
        if type(test['channels']) is not int or test['channels'] != (2 if test['name'].endswith('stereo') else 1):
            raise ValueError('Wrong native input channel count')
        if type(test['output_channels']) is not int or test['output_channels'] != (1 if alignment_test else 2):
            raise ValueError('Wrong native output channel count')
        sha256_value(test['input_sha256'])
        sha256_value(test['output_sha256'])
        for name in ('peak','rms'):
            number(test[name], 0, sys.float_info.max)
            if test[name] <= 0:
                raise ValueError('Native fixture output is silent')
        if not alignment_test:
            sha256_value(test['reference_sha256'])
            if test['reference_sha256'] != test['reference_sha256'].lower():
                raise ValueError('Reference digest must be lowercase')
            number(test['max_abs_error'], 0, 1e-6)
            number(test['tolerance'], 1e-6, 1e-6)
            if test['peak'] > 1 or test['rms'] <= 1e-7:
                raise ValueError('Native scale/bypass fixture normalized range or energy invalid')
        if test['rms'] > test['peak'] + 1e-12:
            raise ValueError('Inconsistent native peak/RMS')
        if not isinstance(test['detail'], str) or not test['detail'].strip():
            raise ValueError('Missing native assertion detail')


def validate_doctor(report, validator):
    if not validator['accepts'](report, validator['SCHEMA']['$defs']['doctor']):
        raise ValueError('doctor failed complete reviewed schema/state invariants')
    if report['ok'] is not False:
        raise ValueError('Expected unavailable doctor without cable')
    checks = {check['name']: check for check in report['checks']}
    required = {'build-target','rnnoise-offline','vb-cable','microphone-metadata',
                'config','streams','end-to-end'}
    if not required <= checks.keys() or len(checks) != len(report['checks']):
        raise ValueError('Missing or duplicate native diagnostic checks')
    for name in ('build-target','rnnoise-offline','config'):
        if checks[name]['ok'] is not True or checks[name]['code'] != 'OK':
            raise ValueError(f'Native prerequisite check failed: {name}')
    if checks['vb-cable']['code'] != 'E_CABLE_MISSING' or checks['vb-cable']['severity'] != 'error':
        raise ValueError('Expected E_CABLE_MISSING on driver-free test host')
    for name in ('streams','end-to-end'):
        if checks[name]['code'] != 'NOT_TESTED' or checks[name]['severity'] != 'warning' or checks[name]['ok'] is not False:
            raise ValueError('doctor pretended to exercise real audio/permission')
    state = report['state']
    if state['phase'] != 'idle' or any(state[k] for k in ('available','enabled','source_connected','output_connected','effect_requested')):
        raise ValueError('doctor opened streams or retained a running session')


def command(executable, arguments, expected):
    # STARTUPINFO only suppresses console windows; it never detaches a child.
    process = subprocess.Popen([str(executable), *arguments], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, encoding="utf-8")
    try:
        stdout, stderr = process.communicate(timeout=30)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        raise RuntimeError(f"Timeout: {executable.name}")
    if process.returncode != expected:
        raise RuntimeError(f"{executable.name} {arguments}: exit {process.returncode}, expected {expected}: {stderr}")
    return stdout


def run(stage):
    validator = contract_validator()
    engine = stage / "nvclean-engine.exe"
    validate_self_test(report_loads(command(engine, ["self-test", "--json"], 0)), stage)
    validate_doctor(report_loads(command(engine, ["doctor", "--json"], 3)), validator)
    # Frozen GUI must construct/destroy Tk and hello/shutdown its engine only.
    command(stage / "nvclean-app.exe", ["--smoke-test"], 0)
    print("Offline DLL, doctor and frozen Tcl/Tk GUI checks passed; AUDIO NOT TESTED")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", type=Path, required=True)
    args = parser.parse_args()
    if sys.platform != "win32":
        parser.error("Native Windows required")
    # Do not let an installed Python or MSYS runtime mask missing bundled DLLs.
    os.environ["PATH"] = str(Path(os.environ["SystemRoot"]) / "System32")
    for key in ("PYTHONHOME", "PYTHONPATH", "TCL_LIBRARY", "TK_LIBRARY"):
        os.environ.pop(key, None)
    run(args.stage.resolve())


if __name__ == "__main__":
    main()
