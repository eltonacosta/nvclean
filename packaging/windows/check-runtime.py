#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline native/package checks. Never starts an audio stream."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys


def invalid_constant(value):
    raise ValueError(f"Nonfinite JSON value: {value}")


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
    engine = stage / "nvclean-engine.exe"
    result = json.loads(command(engine, ["self-test", "--json"], 0), parse_constant=invalid_constant)
    if result.get("ok") is not True:
        raise ValueError("RNNoise self-test did not report ok=true")
    doctor = json.loads(command(engine, ["doctor", "--json"], 3), parse_constant=invalid_constant)
    if doctor.get("ok") is not False or not isinstance(doctor.get("checks"), list):
        raise ValueError("doctor must report structured unavailability without VB-CABLE")
    if not any(check.get("code") == "E_CABLE_MISSING" for check in doctor["checks"]):
        raise ValueError("Expected E_CABLE_MISSING on the driver-free test host")
    if not any(check.get("code") == "NOT_TESTED" and check.get("severity") == "warning"
               and check.get("ok") is False for check in doctor["checks"]):
        raise ValueError("doctor must not pretend to validate permission/audio without streams")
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
