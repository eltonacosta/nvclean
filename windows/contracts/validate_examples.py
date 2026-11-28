#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only, stdlib checks of the exact JSON Schema subset used in this folder.

Not a general JSON Schema implementation or an independent product review.
If jsonschema is already available, also cross-check with its draft validator.
Never install dependencies or open audio. Run as a script to avoid local pycache.
"""
from __future__ import annotations

import copy
import json
import math
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parent
KEYWORDS = {
    "$schema", "$id", "title", "$defs", "$ref", "type", "const", "enum",
    "oneOf", "allOf", "if", "then", "else", "properties", "required",
    "additionalProperties", "minimum", "maximum", "exclusiveMinimum",
    "minLength", "maxLength", "pattern", "items", "minItems", "maxItems",
    "uniqueItems", "contains", "minContains", "maxContains", "maxProperties",
}


def reject_constant(value):
    raise ValueError(f"Non-JSON number: {value}")


def unique_pairs(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate key: {key}")
        result[key] = value
    return result


def strict_loads(text):
    return json.loads(text, parse_constant=reject_constant, object_pairs_hook=unique_pairs)


SCHEMA = strict_loads((ROOT / "protocol-v1.schema.json").read_text(encoding="utf-8"))


def resolve(ref):
    if not ref.startswith("#/"):
        raise ValueError(f"Only local references supported: {ref}")
    value = SCHEMA
    for token in ref[2:].split("/"):
        value = value[token.replace("~1", "/").replace("~0", "~")]
    return value


def inspect_schema(node):
    """Refuse an unknown keyword instead of silently ignoring it."""
    if not isinstance(node, dict):
        raise ValueError("This subset expects object schemas")
    unknown = set(node) - KEYWORDS
    if unknown:
        raise ValueError(f"Unsupported schema keywords: {unknown}")
    if "$ref" in node:
        resolve(node["$ref"])
    for key in ("properties", "$defs"):
        for child in node.get(key, {}).values():
            inspect_schema(child)
    for key in ("oneOf", "allOf"):
        for child in node.get(key, []):
            inspect_schema(child)
    for key in ("if", "then", "else", "items", "contains"):
        if key in node:
            inspect_schema(node[key])


def is_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def same(left, right):
    # JSON equality distinguishes booleans from numbers, unlike Python ==.
    if type(left) is bool or type(right) is bool:
        return type(left) is type(right) and left == right
    if is_number(left) and is_number(right):
        return left == right
    if type(left) is not type(right):
        return False
    if isinstance(left, list):
        return len(left) == len(right) and all(same(a, b) for a, b in zip(left, right))
    if isinstance(left, dict):
        return left.keys() == right.keys() and all(same(left[k], right[k]) for k in left)
    return left == right


def accepts(value, schema):
    if "$ref" in schema and not accepts(value, resolve(schema["$ref"])):
        return False
    types = {
        "object": lambda x: isinstance(x, dict),
        "array": lambda x: isinstance(x, list),
        "string": lambda x: isinstance(x, str),
        "boolean": lambda x: type(x) is bool,
        "null": lambda x: x is None,
        "number": is_number,
        "integer": lambda x: is_number(x) and x == int(x),
    }
    if "type" in schema and not types[schema["type"]](value):
        return False
    if "const" in schema and not same(value, schema["const"]):
        return False
    if "enum" in schema and not any(same(value, v) for v in schema["enum"]):
        return False
    if "oneOf" in schema and sum(accepts(value, s) for s in schema["oneOf"]) != 1:
        return False
    if "allOf" in schema and not all(accepts(value, s) for s in schema["allOf"]):
        return False
    if "if" in schema:
        branch = "then" if accepts(value, schema["if"]) else "else"
        if branch in schema and not accepts(value, schema[branch]):
            return False
    if isinstance(value, dict):
        if not set(schema.get("required", [])) <= value.keys():
            return False
        props = schema.get("properties", {})
        if schema.get("additionalProperties") is False and not value.keys() <= props.keys():
            return False
        if "maxProperties" in schema and len(value) > schema["maxProperties"]:
            return False
        if any(not accepts(value[k], s) for k, s in props.items() if k in value):
            return False
    if isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            return False
        if "maxItems" in schema and len(value) > schema["maxItems"]:
            return False
        if "items" in schema and not all(accepts(v, schema["items"]) for v in value):
            return False
        if schema.get("uniqueItems") and any(same(v, p) for i, v in enumerate(value) for p in value[:i]):
            return False
        if "contains" in schema:
            matches = sum(accepts(v, schema["contains"]) for v in value)
            if matches < schema.get("minContains", 1):
                return False
            if "maxContains" in schema and matches > schema["maxContains"]:
                return False
    if isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            return False
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            return False
        if "pattern" in schema and re.search(schema["pattern"], value) is None:
            return False
    if is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            return False
        if "maximum" in schema and value > schema["maximum"]:
            return False
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            return False
    return True


def main():
    inspect_schema(SCHEMA)
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        reference = None
    else:
        Draft202012Validator.check_schema(SCHEMA)
        reference = Draft202012Validator(SCHEMA)

    count = 0
    valid = []
    invalid_lines = (ROOT / "examples/invalid.ndjson").read_text(encoding="utf-8").splitlines()
    reasons = strict_loads((ROOT / "examples/invalid-reasons.json").read_text(encoding="utf-8"))
    if set(reasons) != {str(i) for i in range(1, len(invalid_lines) + 1)}:
        raise ValueError("Invalid examples need exactly one reason per line")

    def check(value, expected, label):
        nonlocal count
        actual = accepts(value, SCHEMA)
        if actual != expected:
            raise ValueError(f"{label}: expected valid={expected}, got {actual}")
        if reference is not None and reference.is_valid(value) != actual:
            raise ValueError(f"{label}: disagreement with jsonschema")
        count += 1

    for filename, expected in (("valid.ndjson", True), ("invalid.ndjson", False), ("invalid-states.ndjson", False)):
        for index, line in enumerate((ROOT / "examples" / filename).read_text(encoding="utf-8").splitlines(), 1):
            if len(line.encode("utf-8")) > 65536:
                raise ValueError(f"{filename}:{index}: oversized fixture")
            try:
                value = strict_loads(line)
            except ValueError:
                if expected:
                    raise
                count += 1
                continue
            check(value, expected, f"{filename}:{index}")
            if expected:
                valid.append(value)

    # Systematic negative tests for strict params and envelope fields.
    for value in valid:
        if "method" in value:
            bad = copy.deepcopy(value)
            bad["params"]["unexpected"] = True
            check(bad, False, f"extra param for {value['method']}")
        bad = copy.deepcopy(value)
        bad["unexpected"] = True
        check(bad, False, "extra envelope field")

    # Required fields at every represented schema shape; validate defs directly.
    sample_state = next(v["result"] for v in valid if v.get("id") == 3 and v.get("ok") is True)
    sample_hello = next(v["result"] for v in valid if v.get("id") == 1 and v.get("ok") is True)
    sample_devices = next(v["result"] for v in valid if v.get("id") == 2 and v.get("ok") is True)
    sample_doctor = next(v["result"] for v in valid if v.get("id") == 12 and v.get("ok") is True)
    samples = {
        "snapshot": sample_state,
        "device": sample_devices["capture"][0],
        "devices": sample_devices,
        "hello": sample_hello,
        "capabilities": sample_hello["capabilities"],
        "doctor": sample_doctor,
        "check": sample_doctor["checks"][0],
        "error": next(v["error"] for v in valid if v.get("ok") is False),
        "warning": next(v["state"]["warnings"][0] for v in valid if v.get("event") == "state"),
    }
    for name, value in samples.items():
        schema = SCHEMA["$defs"][name]
        if not accepts(value, schema):
            raise ValueError(f"Invalid sample for $defs/{name}")
        for field in schema["required"]:
            bad = copy.deepcopy(value)
            del bad[field]
            if accepts(bad, schema):
                raise ValueError(f"Missing {name}.{field} accepted")
            count += 1
        bad = copy.deepcopy(value)
        bad["unexpected"] = True
        if accepts(bad, schema):
            raise ValueError(f"Extra field accepted in {name}")
        count += 1

    # State invariants and typed nested values must not silently accept bad data.
    for path, replacement in (
        (("enabled",), True), (("available",), False), (("source_connected",), False),
        (("output_connected",), False), (("phase",), "idle"), (("last_positive_intensity",), 0),
        (("processing", "frame_samples"), 441), (("formats", "capture_mix_rate_hz"), None),
        (("metrics", "clock_adjust_ppm"), 1001), (("metrics", "overruns"), -1),
        (("warnings",), ["warning"]),
    ):
        bad = copy.deepcopy(sample_state)
        target = bad
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = replacement
        check({"v": 1, "id": 90, "ok": True, "result": bad}, False, f"bad snapshot {path}")

    bad = copy.deepcopy(sample_doctor)
    bad["ok"] = True
    check({"v": 1, "id": 91, "ok": True, "result": bad}, False, "doctor false health")
    bad = copy.deepcopy(next(v for v in valid if v.get("ok") is False))
    bad["error"]["hresult"] = -2004287484
    check(bad, False, "HRESULT must be hex string or null")

    # R-01: schema validity alone cannot guarantee total UTF-8 wire length.
    # Pure reference serialization/overflow policy, not production engine code.
    def wire_bytes(value):
        return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")

    def bounded_response(value, state):
        if len(wire_bytes(value)) <= 65536:
            return value
        fallback = {
            "v": 1, "id": value["id"], "ok": False,
            "error": {"code": "E_INTERNAL", "message": "Response exceeds 65536 UTF-8 bytes.", "retryable": False, "hresult": None},
            "state": state,
        }
        if len(wire_bytes(fallback)) > 65536:
            raise ValueError("Internal invariant broken: even fallback cannot fit")
        return fallback

    devices = copy.deepcopy(sample_devices)
    device = copy.deepcopy(devices["capture"][0])
    devices["capture"] = [dict(device, id=str(i) + "x" * (4096 - len(str(i)))) for i in range(17)]
    devices["render"] = []
    oversized = {"v": 1, "id": 92, "ok": True, "result": devices}
    check(oversized, True, "17 endpoints are structurally valid before byte gate")
    if len(wire_bytes(oversized)) <= 65536:
        raise ValueError("R-01 probe did not exceed byte limit")
    fallback = bounded_response(oversized, sample_state)
    check(fallback, True, "bounded response fallback")
    if fallback["id"] != oversized["id"] or fallback["state"] != sample_state or "result" in fallback:
        raise ValueError("Overflow fallback must preserve id/full state, not partial devices")
    if len(oversized["result"]["capture"]) != 17:
        raise ValueError("Device list silently mutated/truncated")

    # Maximum escaping (6 bytes per control character), maximum IDs, six
    # distinct warnings, snapshot error and envelope error simultaneously.
    max_state = copy.deepcopy(sample_state)
    max_state.update(phase="waiting_device", available=False, enabled=False,
                     source_connected=False, output_connected=False,
                     mic_id="\x01" * 4096, output_id="\x02" * 4096,
                     revision=9007199254740991, effect_requested=True,
                     intensity=0.9999999999999999)
    max_state["processing"]["dry_delay_samples"] = 9007199254740991
    max_state["formats"].update(capture_mix_rate_hz=9007199254740991, render_mix_rate_hz=9007199254740991)
    max_state["metrics"].update(queued_ms=9007199254740991, underruns=9007199254740991,
                               overruns=9007199254740991, discontinuities=9007199254740991,
                               clock_adjust_ppm=-0.0000000000000001)
    max_state["error"] = {"code": "E_CLOCK_ADJUST_UNSUPPORTED", "message": "\x03" * 128, "retryable": False, "hresult": "0xFFFFFFFF"}
    warning_codes = SCHEMA["$defs"]["warning"]["properties"]["code"]["enum"]
    # QA-03: category uniqueness, not whole-object equality. Check every
    # category with identical and different messages, as well as absent codes.
    for code in warning_codes:
        for second_message in ("Primeiro aviso fictício.", "Outro aviso fictício."):
            bad = copy.deepcopy(sample_state)
            bad["warnings"] = [
                {"code": code, "message": "Primeiro aviso fictício."},
                {"code": code, "message": second_message},
            ]
            check({"v": 1, "id": 94, "ok": True, "result": bad}, False, f"duplicate warning code {code}")
        good = copy.deepcopy(sample_state)
        good["warnings"] = [{"code": code, "message": "Aviso fictício único."}]
        check({"v": 1, "id": 95, "ok": True, "result": good}, True, f"single warning code {code}")

    # Exercise the supported contains counting semantics independently of the
    # six-code rule: default min=1, min=0 allowing no matches, exact max, and
    # min/max ignored for non-arrays or when contains is absent (draft 2020-12).
    for value, schema, expected in (
        ([], {"contains": {"const": "x"}}, False),
        ([], {"contains": {"const": "x"}, "minContains": 0, "maxContains": 1}, True),
        (["x"], {"contains": {"const": "x"}, "minContains": 0, "maxContains": 1}, True),
        (["x", "x"], {"contains": {"const": "x"}, "minContains": 0, "maxContains": 1}, False),
        (["x", "y", "x"], {"contains": {"const": "x"}, "minContains": 2, "maxContains": 2}, True),
        (["x"], {"contains": {"const": "x"}, "minContains": 2}, False),
        (["x", "x"], {"maxContains": 0}, True),
        ({}, {"contains": {"const": "x"}, "minContains": 2}, True),
    ):
        if accepts(value, schema) != expected:
            raise ValueError("contains/minContains/maxContains subset regression")
        if reference is not None and Draft202012Validator(schema).is_valid(value) != expected:
            raise ValueError("contains counting disagrees with draft 2020-12")
        count += 1

    max_state["warnings"] = [{"code": code, "message": "\x04" * 128} for code in warning_codes]
    max_fallback = bounded_response(dict(oversized, id=9007199254740991), max_state)
    check(max_fallback, True, "maximum escaped fallback snapshot")
    max_bytes = len(wire_bytes(max_fallback))
    for path, replacement in ((("error", "message"), "x" * 129), (("warnings",), max_state["warnings"] + [max_state["warnings"][0]])):
        bad = copy.deepcopy(max_state)
        target = bad
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = replacement
        check({"v": 1, "id": 93, "ok": False, "error": max_fallback["error"], "state": bad}, False, "unbounded snapshot diagnostic")
    # Non-ASCII valid Unicode may be four bytes per codepoint, still bounded.
    unicode_state = copy.deepcopy(max_state)
    unicode_state["mic_id"] = "\U0001f3a4" * 4096
    unicode_state["output_id"] = "\U0001f3a4" * 4096
    check(bounded_response(oversized, unicode_state), True, "maximum Unicode IDs")
    count += 4  # overflow, identity, unchanged enumeration, maximum-byte assertions

    print(f"PASS: {count} example/subset checks; local refs and keywords inspected.")
    print(f"Wire probes: devices={len(wire_bytes(oversized))} bytes; maximum escaped fallback={max_bytes} bytes <=65536.")
    print("jsonschema draft validation: " + ("PASS" if reference else "NOT RUN (package absent; no installation attempted)."))
    print("No audio, Windows runtime, blocked stdout/cancellation, build, independent review, or product acceptance tested.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
