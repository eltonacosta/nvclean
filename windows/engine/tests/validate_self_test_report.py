"""Strict CI gate for self-test report v1; no audio/DLL is executed by this script.

Usage: python -B validate_self_test_report.py report.json path/to/native/rnnoise.dll
Requires the report produced by the built engine with exit0, not a unit-test mock.
Hash links the reported loaded DLL file to the staged artifact; not attestation of
an untrusted engine. The reviewed engine code remains the source of execution proof.
"""
import hashlib
import json
import math
from pathlib import Path
import re
import sys


def validate(report, dll_path):
    def require(condition, message):
        if not condition:
            raise ValueError(message)

    def number(value):
        return type(value) in (int, float) and math.isfinite(value)

    def digest(value):
        return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None

    require(isinstance(report, dict), "report object required")
    require(report.get("report_version") == 1, "report_version1 required")
    require(report.get("kind") == "rnnoise-real-offline", "real-DLL report kind required")
    require(report.get("ok") is True and report.get("audio_captured") is False, "offline aggregate success required")
    require(isinstance(report.get("engine_version"), str) and bool(report["engine_version"]), "engine version required")
    dll = report.get("dll", {})
    require(dll.get("loaded") is True, "real DLL loaded required")
    require(dll.get("abi") == "cdecl" and dll.get("model") == "builtin-default", "DLL ABI/model required")
    require(dll.get("exports") == ["rnnoise_get_frame_size", "rnnoise_create", "rnnoise_process_frame", "rnnoise_destroy"], "four exports required")
    dll_path = Path(dll_path).resolve(strict=True)
    require(digest(dll.get("sha256")), "DLL SHA256 required")
    require(dll["sha256"] == hashlib.sha256(dll_path.read_bytes()).hexdigest(), "reported DLL hash differs from staged artifact")
    # On Windows, samefile accepts case/short-path differences without trusting a
    # report-selected file. The caller supplies the expected staging DLL path.
    require(Path(dll.get("path", "")).is_absolute() and Path(dll["path"]).samefile(dll_path), "loaded DLL origin must match caller's staged native DLL")
    processing = report.get("processing", {})
    require(processing.get("rate_hz") == 48000 and processing.get("frame_samples") == 480 and processing.get("channels") == [1, 2], "processing shape mismatch")
    alignment = report.get("alignment", {})
    require(alignment.get("measured") is True, "real alignment measurement required")
    delay = alignment.get("delay_samples")
    require(type(delay) is int and 0 <= delay <= 1920 and delay == processing.get("dry_delay_samples"), "measured delay mismatch")
    require(alignment.get("search_max_samples") == 1920 and number(alignment.get("correlation")) and .65 <= alignment["correlation"] <= 1.0000001, "alignment correlation required")
    require(alignment.get("fixture_id") == "voiced-marker-v2" and alignment.get("reference_filter") == "rnnoise-v0.2-highpass", "versioned real alignment fixture required")
    require(alignment.get("peak_exclusion_samples") == 8, "alignment peak exclusion mismatch")
    require(number(alignment.get("distant_correlation")) and number(alignment.get("distant_margin")) and alignment["distant_margin"] >= .05, "distant-peak separation required")
    require(abs(alignment["correlation"] - alignment["distant_correlation"] - alignment["distant_margin"]) < 1e-9, "distant margin inconsistent")
    require(number(alignment.get("adjacent_margin")) and alignment["adjacent_margin"] >= .0001, "unique sample peak required")
    tests = report.get("tests")
    names = {"alignment-real", "bypass-mono-replica", "bypass-stereo", "wet-scale-mono", "wet-scale-stereo"}
    require(isinstance(tests, list) and len(tests) == 5 and {t.get("name") for t in tests} == names, "five distinct executed fixtures required")
    for test in tests:
        name = test["name"]
        require(test.get("passed") is True and test.get("finite") is True, "fixture must pass/finitude:" + name)
        require(test.get("samples") == (38400 if name == "alignment-real" else 15360), "fixture sample count mismatch:" + name)
        require(test.get("channels") == (2 if name.endswith("stereo") else 1), "fixture channels mismatch:" + name)
        require(test.get("output_channels") == (1 if name == "alignment-real" else 2), "output channel count mismatch:" + name)
        require(digest(test.get("input_sha256")) and digest(test.get("output_sha256")), "fixture input/output hashes required:" + name)
        require(number(test.get("peak")) and number(test.get("rms")) and test["peak"] > 0 and test["rms"] > (0 if name == "alignment-real" else 1e-7), "nonzero finite output measures required:" + name)
        require(isinstance(test.get("detail"), str) and bool(test["detail"]), "fixture detail required:" + name)
        if name != "alignment-real":
            require(digest(test.get("reference_sha256")), "independent reference hash required:" + name)
            require(number(test.get("max_abs_error")) and 0 <= test["max_abs_error"] <= .000001 and test.get("tolerance") == .000001, "scale/bypass comparison required:" + name)
            require(test["peak"] <= 1, "normalized output required:" + name)
    return True


def strict_load(text):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def nonfinite(_):
        raise ValueError("non-finite JSON constant")

    return json.loads(text, object_pairs_hook=unique, parse_constant=nonfinite)


if __name__ == "__main__":
    try:
        validate(strict_load(Path(sys.argv[1]).read_text(encoding="utf-8")), sys.argv[2])
        print("real-DLL self-test report v1 accepted; hardware audio remains NOT_TESTED")
    except (ValueError, KeyError, TypeError, OSError, IndexError) as error:
        print("self-test report rejected: " + str(error), file=sys.stderr)
        raise SystemExit(1)
