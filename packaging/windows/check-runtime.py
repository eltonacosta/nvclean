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

CONTRACT = Path(__file__).resolve().parents[2] / 'windows/contracts'
CONTRACT_HASHES = {
    'protocol-v1.schema.json': 'ebfcd4db8bc82d2e6ccb55de37727d48245d08053ecad18a1d2624825d2f9c29',
    'validate_examples.py': '1bb5f2d1287030dc628dcfbced2063b460d144b1b2b45e9dfba9114d0d92f989',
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


def validate_self_test(report):
    # Current native Backend report: numeric alignment from a real DLL fixture,
    # not merely ok/dll_executed labels. Threshold matches calibrate() rejection.
    required = {'ok','audio_captured','dll_executed','dry_delay_samples',
                'alignment_correlation','frame_samples','rate_hz'}
    if not isinstance(report, dict) or set(report) != required:
        raise ValueError('Incomplete or unknown native self-test report shape')
    if report['ok'] is not True or report['audio_captured'] is not False or report['dll_executed'] is not True:
        raise ValueError('Native offline DLL fixture not successful')
    for name, expected in [('frame_samples', 480), ('rate_hz',48000)]:
        if type(report[name]) is not int or report[name] != expected:
            raise ValueError(f'Unexpected self-test {name}')
    delay = report['dry_delay_samples']
    correlation = report['alignment_correlation']
    if type(delay) is not int or not 0 <= delay <= 1920:
        raise ValueError('Invalid measured dry alignment delay')
    if type(correlation) not in (int, float) or not math.isfinite(correlation) or not 0.45 <= correlation <= 1:
        raise ValueError('Weak/nonfinite native alignment correlation')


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
    validate_self_test(report_loads(command(engine, ["self-test", "--json"], 0)))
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
