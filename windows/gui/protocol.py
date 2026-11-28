# SPDX-License-Identifier: GPL-3.0-or-later
"""Contrato NDJSON v1 e estado único, sem dependência de Tk ou subprocessos."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
import re
import time

MAX_LINE = 64 * 1024
MAX_COUNTER = 2**53 - 1
METHODS = {
    "hello": (), "devices": (), "start": ("mic_id", "output_id"),
    "status": (), "on": (), "off": (), "toggle": (),
    "intensity": ("value",), "mic": ("id",), "reconnect": (),
    "stop": (), "doctor": (), "shutdown": (),
}
MUTATORS = {"start", "on", "off", "toggle", "intensity", "mic", "reconnect", "stop", "shutdown"}
PHASES = {"idle", "starting", "running", "waiting_device", "stopping", "error"}
ERROR_CODES = {
    "E_PROTOCOL_VERSION", "E_INVALID_ARGUMENT", "E_BUSY", "E_NOT_RUNNING",
    "E_CABLE_MISSING", "E_OUTPUT_UNVERIFIED", "E_FEEDBACK_SOURCE", "E_MIC_NOT_FOUND",
    "E_DEVICE_DISCONNECTED", "E_ACCESS_DENIED", "E_DEVICE_BUSY", "E_FORMAT_UNSUPPORTED",
    "E_CLOCK_ADJUST_UNSUPPORTED", "E_DLL_MISSING", "E_DLL_INVALID", "E_RNNOISE_ABI",
    "E_AUDIO_STALL", "E_TIMEOUT", "E_INTERNAL", "E_CONFIG_INVALID", "E_CONFIG_WRITE_FAILED",
}
WARNING_CODES = {"E_CONFIG_INVALID", "E_CONFIG_WRITE_FAILED", "NOT_TESTED",
                 "W_FEEDBACK_EXTERNAL", "W_MMCSS_UNAVAILABLE", "W_AUDIO_DISCONTINUITY"}


class ProtocolError(ValueError):
    """Mensagem inválida: o cliente deve fechar somente seu motor filho."""


class CommandTimeout(ProtocolError):
    """Estado incerto: consultar status, nunca repetir automaticamente mutadores."""


def integer(value, minimum=0):
    return type(value) is int and minimum <= value <= MAX_COUNTER


def number(value):
    try:
        return type(value) in (int, float) and math.isfinite(value)
    except OverflowError:
        return False


def require(condition, message):
    if not condition:
        raise ProtocolError(message)


def exact(value, keys, message):
    require(type(value) is dict and set(value) == set(keys.split()), message)


def text(value, maximum=256):
    return type(value) is str and 1 <= len(value) <= maximum


def endpoint(value):
    return text(value, 4096)


def _scalar_string(value):
    require(not any(0xD800 <= ord(char) <= 0xDFFF for char in value),
            "String JSON contém surrogate isolado; Unicode escalar obrigatório.")


def _pairs(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, "Chave JSON duplicada.")
        result[key] = value
    return result


def _finite_tree(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(key, str):
                _scalar_string(key)
            _finite_tree(item)
    elif isinstance(value, list):
        for item in value:
            _finite_tree(item)
    elif type(value) is float:
        require(math.isfinite(value), "Número JSON não finito.")
    elif isinstance(value, str):
        _scalar_string(value)


def decode_line(raw: bytes) -> dict:
    require(len(raw) - 1 <= MAX_LINE, "Linha do motor excede 64 KiB antes de LF.")
    require(raw.endswith(b"\n"), "Linha incompleta do motor.")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_pairs,
                           parse_constant=lambda _: (_ for _ in ()).throw(
                               ProtocolError("Constante JSON inválida.")))
        _finite_tree(value)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ProtocolError(f"JSON do motor inválido: {exc}") from exc
    require(type(value) is dict, "Mensagem do motor não é objeto.")
    require(type(value.get("v")) is int and value["v"] == 1,
            "Versão do protocolo incompatível.")
    return value


def request_line(request_id: int, method: str, params: dict) -> bytes:
    # Inclui método, parâmetros desconhecidos e chaves, antes da serialização.
    _finite_tree({"method": method, "params": params})
    require(integer(request_id, 1), "ID de comando inválido.")
    require(method in METHODS, "Método desconhecido.")
    require(type(params) is dict and set(params) == set(METHODS[method]),
            "Parâmetros do comando inválidos.")
    if method == "intensity":
        require(number(params["value"]) and 0 <= params["value"] <= 1,
                "Intensidade deve estar entre 0 e 1.")
    for key in ("mic_id", "output_id", "id"):
        if key in params:
            require(endpoint(params[key]),
                    "Selecione um dispositivo explícito.")
    try:
        raw = (json.dumps({"v": 1, "id": request_id, "method": method, "params": params},
                          ensure_ascii=False, allow_nan=False) + "\n").encode("utf-8")
    except (UnicodeError, ValueError) as exc:
        raise ProtocolError("Não foi possível serializar comando como JSON UTF-8 válido.") from exc
    require(len(raw) - 1 <= MAX_LINE, "Comando excede 64 KiB antes de LF.")
    return raw


def validate_error(error):
    exact(error, "code message retryable hresult", "Erro do motor inválido.")
    require(all(text(error.get(k)) for k in ("code", "message")) and error["code"] in ERROR_CODES,
            "Erro sem código ou mensagem.")
    require(text(error["message"], 128), "Mensagem de erro excede 128 caracteres.")
    require(type(error.get("retryable")) is bool, "Erro sem retryable.")
    require(error["hresult"] is None or (type(error["hresult"]) is str and
            re.fullmatch(r"0x[0-9A-F]{8}", error["hresult"])), "HRESULT inválido.")


def validate_state(state):
    exact(state, "revision phase available source_connected output_connected enabled effect_requested "
          "intensity last_positive_intensity mic_id output_id processing formats metrics error warnings",
          "Estado do motor inválido.")
    require(integer(state.get("revision")), "Revisão inválida.")
    require(type(state.get("phase")) is str and state["phase"] in PHASES, "Fase inválida.")
    for key in ("available", "source_connected", "output_connected", "enabled", "effect_requested"):
        require(type(state.get(key)) is bool, f"Estado inválido: {key}.")
    for key in ("intensity", "last_positive_intensity"):
        require(number(state.get(key)) and 0 <= state[key] <= 1, f"Estado inválido: {key}.")
    require(state["last_positive_intensity"] > 0, "Última intensidade positiva inválida.")
    for key in ("mic_id", "output_id"):
        require(state[key] is None or endpoint(state[key]),
                f"Estado inválido: {key}.")
    processing = state.get("processing")
    exact(processing, "rate_hz frame_samples channels dry_delay_samples", "Processamento ausente/inválido.")
    require(processing.get("rate_hz") == 48000 and processing.get("frame_samples") == 480,
            "Formato do processamento incompatível.")
    require(type(processing.get("channels")) is int and processing["channels"] in (1, 2) and
            integer(processing.get("dry_delay_samples")),
            "Canais/atraso inválidos.")
    formats = state.get("formats")
    exact(formats, "capture_mix_rate_hz render_mix_rate_hz client_rate_hz", "Formatos inválidos.")
    require(formats.get("client_rate_hz") == 48000,
            "Formato cliente incompatível.")
    for key in ("capture_mix_rate_hz", "render_mix_rate_hz"):
        require(key in formats and (formats[key] is None or integer(formats[key], 1)),
                "Taxa do dispositivo inválida.")
    metrics = state.get("metrics")
    exact(metrics, "queued_ms underruns overruns discontinuities clock_adjust_ppm", "Métricas ausentes/inválidas.")
    require(number(metrics.get("queued_ms")) and 0 <= metrics["queued_ms"] <= MAX_COUNTER and
            number(metrics.get("clock_adjust_ppm")) and -1000 <= metrics["clock_adjust_ppm"] <= 1000,
            "Métricas inválidas.")
    for key in ("underruns", "overruns", "discontinuities"):
        require(integer(metrics.get(key)), "Contador inválido.")
    require("error" in state, "Estado sem erro explícito.")
    if state["error"] is not None:
        validate_error(state["error"])
    require(type(state.get("warnings")) is list and len(state["warnings"]) <= 6, "Avisos inválidos.")
    warning_codes = set()
    for warning in state["warnings"]:
        exact(warning, "code message", "Aviso inválido.")
        require(text(warning["code"]) and warning["code"] in WARNING_CODES and
                text(warning["message"], 128) and warning["code"] not in warning_codes, "Aviso inválido.")
        warning_codes.add(warning["code"])
    require(state["enabled"] == (state["available"] and state["effect_requested"] and
                                state["intensity"] > 0), "Estado ON inconsistente.")
    require(not state["available"] or (state["phase"] == "running" and
            state["source_connected"] and state["output_connected"] and
            state["mic_id"] is not None and state["output_id"] is not None and
            state["error"] is None and formats["capture_mix_rate_hz"] is not None and
            formats["render_mix_rate_hz"] is not None),
            "Disponibilidade inconsistente.")
    require(state["phase"] != "running" or state["available"], "Running sem streams disponíveis.")
    require(state["effect_requested"] == (state["intensity"] > 0), "Pedido/mix inconsistente.")
    require(state["phase"] not in {"idle", "error"} or not (
            state["source_connected"] or state["output_connected"]), "Streams indevidos no estado.")
    require(state["phase"] != "idle" or (not state["effect_requested"] and state["intensity"] == 0),
            "Idle não pode manter pedido de efeito.")
    require(not state["source_connected"] or state["output_connected"],
            "Captura aberta sem stream de destino.")
    return state


def validate_devices(result):
    exact(result, "capture render", "Lista de dispositivos inválida.")
    seen = set()
    for flow, key in (("capture", "capture"), ("render", "render")):
        require(type(result.get(key)) is list, "Lista de dispositivos ausente.")
        for device in result[key]:
            exact(device, "id name flow active channels mix_rate_hz container_id blocked_reason", "Dispositivo inválido.")
            require(endpoint(device["id"]) and all(text(device.get(k)) for k in ("name", "flow")),
                    "Identificação de dispositivo inválida.")
            require(device["id"] and device["flow"] == flow and device["id"] not in seen,
                    "ID/fluxo de dispositivo inválido ou duplicado.")
            seen.add(device["id"])
            require(type(device.get("active")) is bool and integer(device.get("channels"), 1),
                    "Atividade/canais inválidos.")
            require(integer(device["mix_rate_hz"], 1),
                    "Taxa do dispositivo inválida.")
            for field in ("container_id", "blocked_reason"):
                require(device[field] is None or text(device[field]),
                        "Metadados de dispositivo inválidos.")
            require(device["blocked_reason"] is None or device["blocked_reason"] in ERROR_CODES,
                    "Motivo de bloqueio inválido.")
    return result


def validate_hello(result):
    exact(result, "protocol_version app_version engine_version capabilities", "Handshake incompleto.")
    require(type(result["protocol_version"]) is int and result["protocol_version"] == 1,
            "Protocolo do motor incompatível.")
    require(text(result["app_version"]) and text(result["engine_version"]), "Versões ausentes.")
    caps = result["capabilities"]
    exact(caps, "methods events processing_rate_hz frame_samples channels stdio cross_session_control",
          "Capacidades incompletas.")
    require(type(caps["methods"]) is list and len(caps["methods"]) == len(METHODS) and
            all(type(m) is str for m in caps["methods"]) and set(caps["methods"]) == set(METHODS),
            "Métodos obrigatórios ausentes.")
    events = caps["events"]
    require(type(events) is list and all(type(e) is str for e in events) and "state" in events and
            len(set(events)) == len(events) and set(events) <= {"state", "meter"}, "Eventos inválidos.")
    require(caps["processing_rate_hz"] == 48000 and caps["frame_samples"] == 480 and
            caps["channels"] == [1, 2] and all(type(n) is int for n in caps["channels"]) and
            caps["stdio"] is True and caps["cross_session_control"] is False, "Capacidades incompatíveis.")
    return set(events)


@dataclass
class Pending:
    method: str
    deadline: float


class RpcState:
    """Usado apenas na thread da UI; transporte entrega bytes por fila."""

    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.next_id = 1
        self.pending = {}
        self.snapshot = None
        self.last_seq = -1
        self.ready = False
        self.uncertain = False
        self.abandoned = {}
        self.supported_events = {"state"}

    def request(self, method, params=None):
        require(method == "hello" or self.ready, "Motor ainda não confirmou o protocolo.")
        require(not self.uncertain or method in {"status", "shutdown"}, "Estado aguardando reconfirmação.")
        require(not any(p.method == method for p in self.pending.values()),
                "Este comando já está em andamento.")
        request_id = self.next_id
        raw = request_line(request_id, method, {} if params is None else params)
        self.next_id += 1
        self.pending[request_id] = Pending(method, self.clock() + (3 if method == "hello" else 5))
        return request_id, raw

    def apply(self, state):
        validate_state(state)
        if self.snapshot is None or state["revision"] > self.snapshot["revision"]:
            self.snapshot = state
            return True
        return False

    def receive(self, raw):
        message = decode_line(raw)
        if "event" in message:
            require(type(message["event"]) is str and message["event"] in self.supported_events and
                    integer(message.get("seq"), 1), "Evento inválido.")
            if message["event"] == "state":
                exact(message, "v event seq state", "Evento state inválido.")
                validate_state(message.get("state"))
            else:
                exact(message, "v event seq revision input_dbfs output_dbfs", "Evento meter inválido.")
                require(integer(message["revision"]), "Revisão meter inválida.")
                for key in ("input_dbfs", "output_dbfs"):
                    require(message[key] is None or (number(message[key]) and -100 <= message[key] <= 0),
                            "Nível meter inválido.")
            if message["seq"] <= self.last_seq:
                return "event", None, False
            self.last_seq = message["seq"]
            if message["event"] == "meter":
                return "event", None, False  # sem medidor falso na GUI
            return "event", None, self.apply(message["state"])
        require(integer(message.get("id"), 1) and (message["id"] in self.pending or
                message["id"] in self.abandoned),
                "Resposta com ID desconhecido.")
        if message["id"] in self.abandoned:
            # Comando expirado pode ter sido aplicado; só status posterior reconfirma.
            pending = self.abandoned.pop(message["id"])
            validator = RpcState(self.clock)
            validator.pending[message["id"]] = pending
            validator.receive(raw)  # validar mesmo uma resposta que não será aplicada
            return "late", None, False
        pending = self.pending.pop(message["id"])
        require(type(message.get("ok")) is bool, "Resposta sem resultado explícito.")
        if not message["ok"]:
            require(set(message) == {"v", "id", "ok", "error", "state"}, "Resposta de erro inválida.")
            validate_error(message["error"])
            changed = self.apply(message["state"])
            return pending.method, message, changed
        require(set(message) == {"v", "id", "ok", "result"}, "Resposta inválida.")
        result = message["result"]
        changed = False
        if pending.method == "hello":
            self.supported_events = validate_hello(result)
            self.ready = True
        elif pending.method == "devices":
            validate_devices(result)
        elif pending.method == "status" or pending.method in MUTATORS:
            changed = self.apply(result)
            if pending.method == "status":
                self.uncertain = False
        elif pending.method == "doctor":
            exact(result, "ok checks state", "Diagnóstico inválido.")
            require(type(result["ok"]) is bool and type(result["checks"]) is list and
                    bool(result["checks"]), "Diagnóstico inválido.")
            for check in result["checks"]:
                exact(check, "name severity ok code detail", "Verificação inválida.")
                require(all(text(check.get(k)) for k in
                        ("name", "code", "detail")) and type(check.get("ok")) is bool and
                        type(check.get("severity")) is str and
                        check["severity"] in {"info", "warning", "error"}, "Verificação inválida.")
                require(check["code"] in (ERROR_CODES | WARNING_CODES | {"OK"}), "Código de diagnóstico inválido.")
                if check["code"] == "NOT_TESTED":
                    require(not check["ok"] and check["severity"] == "warning", "NOT_TESTED não é passe.")
                if check["code"] == "OK":
                    require(check["ok"] and check["severity"] == "info", "Check OK inconsistente.")
            require(result["ok"] == (not any(not c["ok"] and c["severity"] == "error"
                    for c in result["checks"])), "Saúde do diagnóstico inconsistente.")
            changed = self.apply(result.get("state"))
        return pending.method, message, changed

    def check_timeouts(self):
        expired = [(key, pending) for key, pending in self.pending.items() if self.clock() >= pending.deadline]
        if not expired:
            return
        if self.uncertain or any(p.method == "hello" for _, p in expired):
            raise ProtocolError("Tempo esgotado ao confirmar o motor; encerrando somente o filho.")
        for key, pending in expired:
            self.abandoned[key] = self.pending.pop(key)
        require(len(self.abandoned) <= 64, "Respostas expiradas demais; reinicie a interface.")
        self.uncertain = True
        raise CommandTimeout("Tempo esgotado em " + ", ".join(p.method for _, p in expired) +
                             "; resultado incerto. Consultando estado, sem repetir o comando.")

    def disconnected(self):
        self.ready = False
        self.pending.clear()
        self.snapshot = None
        self.uncertain = False
        self.abandoned.clear()

    @property
    def mutating(self):
        return any(p.method in MUTATORS for p in self.pending.values())
