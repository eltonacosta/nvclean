# SPDX-License-Identifier: GPL-3.0-or-later
"""Decisões de apresentação verificáveis sem display."""
from __future__ import annotations


def device_choices(devices, flow):
    """Inclui bloqueados com explicação; nunca escolhe automaticamente um ID."""
    choices = []
    for index, device in enumerate(devices):
        reason = device["blocked_reason"]
        if not device["active"]:
            reason = reason or "dispositivo inativo"
        # A verificação real do VB-CABLE é responsabilidade do motor. A GUI
        # também rejeita nomes manifestamente incompatíveis, sem inferir ID.
        if flow == "render" and "cable input" not in device["name"].casefold():
            reason = reason or "destino não identificado como CABLE Input"
        if flow == "capture" and "cable output" in device["name"].casefold():
            reason = reason or "CABLE Output não pode ser usado como microfone"
        suffix = f" — indisponível: {reason}" if reason else ""
        choices.append({"id": device["id"], "label": f"{index + 1}. {device['name']}{suffix}",
                        "allowed": reason is None})
    return choices


def selected_id(choices, index):
    if 0 <= index < len(choices) and choices[index]["allowed"]:
        return choices[index]["id"]
    return None


def state_text(state):
    if state is None:
        return "Estado não confirmado — captura e filtro indisponíveis nesta interface."
    phase = state["phase"]
    if phase == "idle":
        return "Parado — nenhum áudio aberto. Escolha origem e destino e clique em Iniciar."
    if phase == "starting":
        return "Iniciando captura… Aguarde a confirmação do motor."
    if phase == "stopping":
        return "Parando captura…"
    if phase == "waiting_device":
        return "Dispositivo desconectado — filtro indisponível. Reconecte o dispositivo e tente Reconectar."
    if phase == "error":
        return "Erro no motor — captura/filtro não confirmados. Consulte Diagnóstico."
    if not state["available"]:
        return "Processamento indisponível — filtro desligado. Consulte Diagnóstico."
    if state["enabled"]:
        return f"Captura ativa — filtro ligado ({round(state['intensity'] * 100)}%)."
    return "Captura ativa — filtro desligado (voz sem efeito / bypass)."


def controls(rpc, transport_ready, mic_id, output_id):
    state = rpc.snapshot
    ready = transport_ready and rpc.ready and not rpc.uncertain
    phase = state["phase"] if state else None
    idle = phase == "idle"
    stable = ready and not rpc.mutating
    active = phase in {"running", "waiting_device", "error"}
    return {
        "devices": ready and not rpc.pending,
        "selection": stable and idle,
        "mic_selection": stable and phase in {"idle", "running", "waiting_device"},
        "mic": stable and phase in {"running", "waiting_device"} and bool(mic_id) and mic_id != state["mic_id"],
        "start": stable and idle and bool(mic_id) and bool(output_id),
        "stop": stable and active,
        "filter": stable and phase in {"running", "waiting_device"},
        "reconnect": stable and phase in {"waiting_device", "error"} and bool(state["mic_id"]),
        "doctor": ready and not rpc.pending,
    }
