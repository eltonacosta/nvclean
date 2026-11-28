# SPDX-License-Identifier: GPL-3.0-or-later
"""Exemplos fictícios do contrato v1; não representam hardware testado."""
import json


def state(revision=1, **updates):
    value = {
        "revision": revision, "phase": "idle", "available": False,
        "source_connected": False, "output_connected": False,
        "enabled": False, "effect_requested": False, "intensity": 0,
        "last_positive_intensity": 1, "mic_id": None, "output_id": None,
        "processing": {"rate_hz": 48000, "frame_samples": 480, "channels": 1,
                       "dry_delay_samples": 480},
        "formats": {"capture_mix_rate_hz": None, "render_mix_rate_hz": None,
                    "client_rate_hz": 48000},
        "metrics": {"queued_ms": 0, "underruns": 0, "overruns": 0,
                    "discontinuities": 0, "clock_adjust_ppm": 0},
        "error": None, "warnings": [],
    }
    value.update(updates)
    return value


def running(revision=2, **updates):
    values = dict(phase="running", available=True, source_connected=True,
                  output_connected=True, mic_id="fictional-mic", output_id="fictional-cable",
                  formats={"capture_mix_rate_hz": 48000, "render_mix_rate_hz": 48000, "client_rate_hz": 48000})
    values.update(updates)
    return state(revision, **values)


def device(device_id="fictional-mic", flow="capture", **updates):
    value = dict(id=device_id, name="Microfone fictício" if flow == "capture" else "CABLE Input fictício",
                 flow=flow, active=True, channels=1, mix_rate_hz=48000,
                 container_id="fictional-container-" + device_id, blocked_reason=None)
    value.update(updates)
    return value


def error(code="E_NOT_RUNNING"):
    return {"code": code, "message": "Mensagem fictícia de teste", "retryable": True,
            "hresult": None}


def line(message):
    return (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")


def response(request_id, result):
    return line({"v": 1, "id": request_id, "ok": True, "result": result})


HELLO = {"protocol_version": 1, "app_version": "test", "engine_version": "test", "capabilities": {
    "methods": ["hello", "devices", "start", "status", "on", "off", "toggle", "intensity", "mic",
                "reconnect", "stop", "doctor", "shutdown"],
    "events": ["state"], "processing_rate_hz": 48000, "frame_samples": 480,
    "channels": [1, 2], "stdio": True, "cross_session_control": False}}
