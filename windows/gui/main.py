# SPDX-License-Identifier: GPL-3.0-or-later
"""GUI Windows separada do GTK/Linux. Nenhuma inicialização durante import."""
from __future__ import annotations

import argparse
import queue
import sys

try:
    from .protocol import CommandTimeout, ProtocolError, RpcState
    from .transport import EngineTransport, resolve_engine
    from .viewmodel import controls, device_choices, selected_id, state_text
except ImportError:
    from protocol import CommandTimeout, ProtocolError, RpcState
    from transport import EngineTransport, resolve_engine
    from viewmodel import controls, device_choices, selected_id, state_text


class Application:
    """Tk somente na thread principal; os workers não chamam sequer after."""

    def __init__(self, root, engine, *, transport_factory=EngineTransport):
        import tkinter as tk
        from tkinter import ttk

        self.root = root
        self.rpc = RpcState()
        self.transport = transport_factory(engine)
        self.transport_ready = False
        self.closing = False
        self.closed_cleanly = False
        self.exit_error = False
        self.slider_timer = None
        self.slider_dirty = False
        self.setting_slider = False
        self.mics = []
        self.outputs = []
        self.status = tk.StringVar(value="Conectando ao motor… Nenhum áudio será aberto ao iniciar a janela.")
        self.notice = tk.StringVar(value="Escolha dispositivos explicitamente; iniciar captura não liga o filtro.")
        self.effective = tk.StringVar(value="Intensidade confirmada: —")
        self.percent = tk.DoubleVar(value=100)
        self.pending_text = tk.StringVar(value="")
        root.title("nvclean — microfone no Windows")
        root.minsize(600, 580)
        root.geometry("760x720")
        root.columnconfigure(0, weight=1)
        root.rowconfigure(0, weight=1)
        frame = ttk.Frame(root, padding=20)
        frame.grid(sticky="nsew")
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(14, weight=1)
        # Controles ttk nativos: respeitar tema, alto contraste e foco Windows,
        # sem impor paleta escura nem desenhar switches por pixels.
        ttk.Label(frame, text="nvclean", font=("Segoe UI", 22, "bold")).grid(sticky="w")
        self.route = ttk.Label(frame, text=(
            "Microfone real → nvclean → CABLE Input\n"
            "No aplicativo de chamada/gravação, selecione CABLE Output como microfone.\n"
            "O VB-CABLE precisa estar instalado separadamente; não usamos seus alto-falantes."),
            justify="left", wraplength=700)
        self.route.grid(row=1, sticky="ew", pady=(6, 16))
        ttk.Label(frame, text="Microfone de origem (Alt+M)", underline=0).grid(row=2, sticky="w")
        self.mic = ttk.Combobox(frame, state="disabled", exportselection=False, height=8)
        self.mic.grid(row=3, sticky="ew", pady=(4, 10))
        self.mic.bind("<<ComboboxSelected>>", self._selection)
        ttk.Label(frame, text="Destino verificado — CABLE Input (Alt+D)").grid(row=4, sticky="w")
        self.output = ttk.Combobox(frame, state="disabled", exportselection=False, height=8)
        self.output.grid(row=5, sticky="ew", pady=(4, 6))
        self.output.bind("<<ComboboxSelected>>", self._selection)
        device_actions = ttk.Frame(frame)
        device_actions.grid(row=6, sticky="w", pady=(0, 12))
        self.refresh_button = ttk.Button(device_actions, text="Atualizar dispositivos", command=self._devices)
        self.refresh_button.grid(row=0, column=0, sticky="w", padx=(0, 8))
        self.mic_button = ttk.Button(device_actions, text="Aplicar microfone escolhido", command=self._change_mic)
        self.mic_button.grid(row=0, column=1, sticky="w")
        actions = ttk.Frame(frame)
        actions.grid(row=7, sticky="ew")
        for index in range(3):
            actions.columnconfigure(index, weight=1)
        self.start_button = ttk.Button(actions, text="Iniciar captura", command=self._start)
        self.stop_button = ttk.Button(actions, text="Parar captura", command=lambda: self._command("stop"))
        self.reconnect_button = ttk.Button(actions, text="Reconectar", command=lambda: self._command("reconnect"))
        for index, button in enumerate((self.start_button, self.stop_button, self.reconnect_button)):
            button.grid(row=0, column=index, sticky="ew", padx=(0, 6 if index < 2 else 0))
        self.status_label = ttk.Label(frame, textvariable=self.status, wraplength=700, justify="left")
        self.status_label.grid(row=8, sticky="ew", pady=(14, 4))
        self.filter_button = ttk.Button(frame, text="Ligar filtro", command=self._filter)
        self.filter_button.grid(row=9, sticky="w", pady=(4, 10))
        intensity = ttk.Frame(frame)
        intensity.grid(row=10, sticky="ew")
        intensity.columnconfigure(0, weight=1)
        ttk.Label(intensity, text="Intensidade do filtro (Alt+I) — zero mantém a voz sem efeito").grid(sticky="w")
        self.scale = ttk.Scale(intensity, from_=0, to=100, variable=self.percent,
                               command=self._slider, takefocus=True)
        self.scale.grid(row=1, sticky="ew", pady=6)
        # Alternativa explícita de teclado, sem depender do tema ttk/versão Tk.
        self.scale.bind("<Left>", lambda _: self._step(-1))
        self.scale.bind("<Right>", lambda _: self._step(1))
        self.scale.bind("<Home>", lambda _: self._set_percent(0))
        self.scale.bind("<End>", lambda _: self._set_percent(100))
        ttk.Label(intensity, textvariable=self.effective).grid(row=2, sticky="w")
        ttk.Label(frame, textvariable=self.pending_text).grid(row=11, sticky="w", pady=(6, 0))
        self.notice_label = ttk.Label(frame, textvariable=self.notice, wraplength=700, justify="left")
        self.notice_label.grid(row=12, sticky="ew", pady=(6, 10))
        self.doctor_button = ttk.Button(frame, text="Diagnóstico (sem iniciar áudio)",
                                        command=lambda: self._command("doctor"))
        self.doctor_button.grid(row=13, sticky="w", pady=(0, 6))
        report_frame = ttk.Frame(frame)
        report_frame.grid(row=14, sticky="nsew")
        report_frame.columnconfigure(0, weight=1)
        report_frame.rowconfigure(0, weight=1)
        self.report = tk.Text(report_frame, height=5, width=40, wrap="word", state="disabled",
                              takefocus=True, font=("Segoe UI", 10))
        self.report.grid(sticky="nsew")
        scrollbar = ttk.Scrollbar(report_frame, orient="vertical", command=self.report.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.report.configure(yscrollcommand=scrollbar.set)
        root.bind("<Alt-m>", lambda _: self._focus(self.mic))
        root.bind("<Alt-d>", lambda _: self._focus(self.output))
        root.bind("<Alt-i>", lambda _: self._focus(self.scale))
        root.bind("<Configure>", self._resize)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self._render()
        self.transport.start()
        root.after(20, self._poll)

    def _focus(self, widget):
        if not widget.instate(["disabled"]):
            widget.focus_set()
        return "break"

    def _resize(self, event):
        if event.widget is self.root:
            width = max(300, event.width - 48)
            for label in (self.route, self.status_label, self.notice_label):
                label.configure(wraplength=width)

    def _selection(self, _=None):
        self.notice.set("Selecione um microfone real e um CABLE Input permitido. Nada será capturado antes de Iniciar.")
        self._render()

    def _ids(self):
        return (selected_id(self.mics, self.mic.current()),
                selected_id(self.outputs, self.output.current()))

    def _start(self):
        mic_id, output_id = self._ids()
        if mic_id and output_id:
            self._command("start", {"mic_id": mic_id, "output_id": output_id})

    def _devices(self):
        if not self.rpc.pending:
            self._command("devices")

    def _change_mic(self):
        mic_id, _ = self._ids()
        if mic_id:
            self._command("mic", {"id": mic_id})

    def _filter(self):
        if self.rpc.snapshot:
            self._command("off" if self.rpc.snapshot["effect_requested"] else "on")

    def _set_percent(self, value):
        if not self.scale.instate(["disabled"]):
            self.percent.set(max(0, min(100, value)))
            self._slider(str(self.percent.get()))
        return "break"

    def _step(self, delta):
        return self._set_percent(round(self.percent.get()) + delta)

    def _slider(self, _):
        if self.setting_slider or self.closing or self.scale.instate(["disabled"]):
            return
        self.slider_dirty = True
        self.pending_text.set(f"Intensidade solicitada: {round(self.percent.get())}% — aguardando confirmação…")
        if self.slider_timer is not None:
            self.root.after_cancel(self.slider_timer)
        self.slider_timer = self.root.after(120, self._send_intensity)

    def _send_intensity(self):
        self.slider_timer = None
        if not self.rpc.mutating and self.rpc.snapshot and self.rpc.snapshot["phase"] in {"running", "waiting_device"}:
            self._command("intensity", {"value": self.percent.get() / 100})
        else:
            self.slider_dirty = False
            self._render()

    def _command(self, method, params=None):
        if self.closing or not self.transport_ready:
            return
        if method != "intensity":
            self._cancel_slider()
        try:
            _, raw = self.rpc.request(method, params)
            self.transport.send(raw)
            self.notice.set("Aguardando resposta do motor…")
            self._render()
        except (ProtocolError, OSError) as exc:
            self._fail(str(exc))

    def _cancel_slider(self):
        if self.slider_timer is not None:
            self.root.after_cancel(self.slider_timer)
            self.slider_timer = None
        self.slider_dirty = False

    def _load_devices(self, result):
        old_mic, old_output = self._ids()
        self.mics = device_choices(result["capture"], "capture")
        self.outputs = device_choices(result["render"], "render")
        for widget, choices, previous, placeholder in (
            (self.mic, self.mics, old_mic, "Escolha um microfone real"),
            (self.output, self.outputs, old_output, "Escolha CABLE Input"),
        ):
            widget.configure(values=[choice["label"] for choice in choices])
            widget.set(placeholder)
            if previous is not None:
                for index, choice in enumerate(choices):
                    if choice["id"] == previous and choice["allowed"]:
                        widget.current(index)  # preserva só escolha explícita anterior
                        break
        allowed_mics = sum(choice["allowed"] for choice in self.mics)
        allowed_outputs = sum(choice["allowed"] for choice in self.outputs)
        notes = []
        if not allowed_mics:
            notes.append("Nenhum microfone permitido. Conecte um microfone real e confira as permissões do Windows.")
        if not allowed_outputs:
            notes.append("CABLE Input permitido não encontrado. Instale/ative o VB-CABLE externo e atualize a lista.")
        elif allowed_outputs > 1:
            notes.append("Há mais de um CABLE Input: escolha explicitamente o destino correto.")
        if allowed_mics and allowed_outputs:
            notes.append("Escolha a origem e o destino; Iniciar captura começa com o filtro desligado.")
        self.notice.set(" ".join(notes))

    def _response(self, raw):
        method, message, changed = self.rpc.receive(raw)
        if method == "late":
            return
        if method == "event":
            if changed:
                self._state_notice()
            return
        if not message["ok"]:
            if method == "shutdown":
                raise ProtocolError("O motor recusou shutdown; encerramento normal não confirmado.")
            if method == "status" and self.rpc.uncertain:
                raise ProtocolError("O motor não conseguiu reconfirmar o estado após timeout.")
            if method == "hello":
                raise ProtocolError("Handshake recusado pelo motor.")
            error = message["error"]
            self.notice.set(f"{error['code']}: {error['message']} Consulte Diagnóstico antes de tentar novamente.")
            self.slider_dirty = False
            return
        if method == "hello":
            self._command("status")
            self._command("devices")
        elif method == "devices":
            self._load_devices(message["result"])
        elif method == "doctor":
            result = message["result"]
            lines = ["Diagnóstico informado pelo motor (não inicia captura):"]
            for check in result["checks"]:
                severity = {"info": "informação", "warning": "aviso", "error": "erro"}[check["severity"]]
                outcome = "OK" if check["ok"] else "não confirmado"
                lines.append(f"{check['name']} — {severity}, {outcome} — {check['code']}: {check['detail']}")
            lines.append("Áudio real, permissões e dispositivos sem teste devem aparecer como NOT_TESTED, não como sucesso.")
            self.report.configure(state="normal")
            self.report.delete("1.0", "end")
            self.report.insert("1.0", "\n\n".join(lines))
            self.report.configure(state="disabled")
            self.notice.set("Diagnóstico recebido. Confira os avisos; isto não comprova captura de áudio real.")
        else:
            self.slider_dirty = False
            self._state_notice()

    def _state_notice(self):
        state = self.rpc.snapshot
        if state and state["error"]:
            self.notice.set(f"{state['error']['code']}: {state['error']['message']} Consulte Diagnóstico.")
        elif state and state["warnings"]:
            # Avisos podem trazer extensão estruturada; não tratá-los como instrução.
            import json
            self.notice.set("Avisos do motor: " + json.dumps(state["warnings"], ensure_ascii=False))
        else:
            self.notice.set("Estado confirmado pelo motor.")

    def _render(self):
        state = None if self.rpc.uncertain or self.closing else self.rpc.snapshot
        status = state_text(state)
        if state and state["phase"] != "idle":
            names = []
            for title, key, choices in (("Origem confirmada", "mic_id", self.mics),
                                         ("Destino confirmado", "output_id", self.outputs)):
                label = next((c["label"] for c in choices if c["id"] == state[key]),
                             "dispositivo não listado" if state[key] else "nenhum")
                names.append(f"{title}: {label}")
            status += "\n" + "\n".join(names)
        self.status.set(status)
        mic_id, output_id = self._ids()
        flags = controls(self.rpc, self.transport_ready and not self.closing, mic_id, output_id)
        for widget, key in ((self.refresh_button, "devices"), (self.start_button, "start"),
                            (self.stop_button, "stop"), (self.reconnect_button, "reconnect"),
                            (self.filter_button, "filter"), (self.scale, "filter"),
                            (self.mic_button, "mic"),
                            (self.doctor_button, "doctor")):
            widget.state(["!disabled"] if flags[key] else ["disabled"])
        self.mic.configure(state="readonly" if flags["mic_selection"] else "disabled")
        self.output.configure(state="readonly" if flags["selection"] else "disabled")
        requested = bool(state and state["effect_requested"])
        self.filter_button.configure(text="Desligar filtro" if requested else "Ligar filtro")
        self.effective.set(f"Intensidade confirmada: {round(state['intensity'] * 100)}%" if state else
                           "Intensidade confirmada: —")
        if state and not self.slider_dirty and not self.rpc.mutating:
            self.setting_slider = True
            self.percent.set(state["intensity"] * 100)
            self.setting_slider = False
        if self.closing:
            self.pending_text.set("Encerrando o motor filho…")
        elif self.rpc.pending:
            self.pending_text.set("Comando em andamento — aguardando confirmação…")
        elif not self.slider_dirty:
            self.pending_text.set("")

    def _poll(self):
        if self.transport.overflow.is_set() and not self.closing:
            self._fail("O motor enviou mensagens demais. Reinicie a interface e consulte Diagnóstico.")
        try:
            for _ in range(64):
                try:
                    kind, value = self.transport.events.get_nowait()
                except queue.Empty:
                    break
                if kind == "connected" and not self.closing:
                    self.transport_ready = True
                    self._command("hello")
                elif kind == "line":
                    if not self.exit_error:
                        self._response(value)
                elif kind == "eof" and not self.closing:
                    self._fail("O motor fechou a conexão. Nenhum filtro continua confirmado; feche e reabra a interface.")
                elif kind == "error":
                    self._fail(value)
                elif kind == "closed":
                    shutdown_pending = any(p.method == "shutdown" for p in self.rpc.pending.values())
                    self.closed_cleanly = (not value["forced"] and value["exit_code"] == 0 and
                                           not shutdown_pending and not self.exit_error)
                    if self.closing:
                        if not self.closed_cleanly:
                            self.exit_error = True
                            from tkinter import messagebox
                            messagebox.showerror("nvclean — encerramento não confirmado",
                                "O motor não encerrou normalmente. Somente o filho desta interface foi encerrado. "
                                "Reabra e consulte Diagnóstico antes de iniciar outra captura.", parent=self.root)
                        self.root.destroy()
                        return
                    if not self.exit_error:
                        self._fail("O motor foi encerrado. Feche e reabra a interface.")
            if not self.closing:
                self.rpc.check_timeouts()
        except CommandTimeout as exc:
            self._cancel_slider()
            self.notice.set(str(exc))
            # O pipe não sinalizou EOF/falha. Status é leitura, nunca retry de toggle.
            if not any(p.method == "status" for p in self.rpc.pending.values()):
                self._command("status")
                self.notice.set(str(exc))
        except (ProtocolError, ValueError, OSError) as exc:
            self._fail(str(exc))
        self._render()
        if self.closing and self.transport.finished.is_set() and self.transport.events.empty():
            self.root.destroy()
            return
        self.root.after(20, self._poll)

    def _fail(self, detail):
        self.exit_error = True
        self._cancel_slider()
        self.rpc.disconnected()  # nunca mantém falso ON após falha/timeout/EOF
        self.transport_ready = False
        self.notice.set(f"{detail} O filho desta interface será encerrado; nenhum outro motor será alterado.")
        self.transport.close(force=True)

    def close(self):
        if self.closing:
            return
        self._cancel_slider()
        if self.transport_ready and self.rpc.ready:
            self._command("shutdown")
        self.closing = True
        # Preserva pending para validar a resposta de shutdown antes do EOF.
        # O indicador/controlos já são desabilitados por closing no render.
        self.transport.close(force=self.exit_error)
        self._render()


def smoke_test(engine):
    """Tk real + motor real, hello/shutdown; NÃO envia start/on ou áudio."""
    import tkinter as tk
    import time

    root = None
    transport = None
    rpc = RpcState()
    result = {"hello": False, "shutdown": False, "closed": False, "error": None}
    try:
        root = tk.Tk()
        root.withdraw()
        if not root.tk.call("info", "patchlevel") or not root.tk.call("package", "require", "Tk"):
            raise RuntimeError("Tcl/Tk não confirmou sua versão.")
        transport = EngineTransport(engine)
        deadline = time.monotonic() + 12

        def fail(message):
            result["error"] = result["error"] or message
            transport.close(force=True)

        def poll():
            try:
                if transport.overflow.is_set():
                    fail("Fila do motor excedeu o limite.")
                for _ in range(64):
                    try:
                        kind, value = transport.events.get_nowait()
                    except queue.Empty:
                        break
                    if kind == "connected":
                        _, raw = rpc.request("hello")
                        transport.send(raw)
                    elif kind == "line" and not result["error"]:
                        method, message, _ = rpc.receive(value)
                        if method != "event":
                            if not message["ok"]:
                                fail(f"{method}: {message['error']['code']}")
                            elif method == "hello":
                                result["hello"] = True
                                _, raw = rpc.request("shutdown")
                                transport.send(raw)
                                transport.close()  # envia antes de EOF, espera até 3s
                            elif method == "shutdown":
                                result["shutdown"] = True
                    elif kind == "error":
                        fail(value)
                    elif kind == "eof" and not result["shutdown"]:
                        fail("EOF antes da confirmação de shutdown.")
                    elif kind == "closed":
                        result["closed"] = not value["forced"] and value["exit_code"] == 0
                        root.quit()
                        return
                rpc.check_timeouts()
                if time.monotonic() >= deadline:
                    fail("Smoke excedeu seu prazo total.")
                if transport.finished.is_set() and transport.events.empty():
                    root.quit()
                    return
            except (ProtocolError, OSError, ValueError) as exc:
                fail(str(exc))
            root.after(20, poll)

        transport.start()
        root.after(20, poll)
        root.mainloop()
    except Exception as exc:
        result["error"] = str(exc)
    finally:
        if transport is not None:
            transport.close(force=bool(result["error"]))
            if not transport.finished.wait(7):
                result["error"] = result["error"] or "Cleanup do motor não terminou."
        if root is not None:
            try:
                root.destroy()
            except Exception as exc:
                result["error"] = result["error"] or f"Falha ao destruir Tk: {exc}"
    success = all(result[k] for k in ("hello", "shutdown", "closed")) and not result["error"]
    return (0, "Tcl/Tk e hello/shutdown do motor verificados; nenhum comando de captura enviado.") if success else (
        1, "Smoke falhou: " + str(result["error"] or "Handshake/cleanup incompleto."))


def main(argv=None):
    parser = argparse.ArgumentParser(description="nvclean Windows — interface de microfone")
    parser.add_argument("--engine", help="Fonte apenas: caminho absoluto de nvclean-engine.exe")
    parser.add_argument("--smoke-test", action="store_true", help="Verifica Tk e motor real sem abrir áudio")
    args = parser.parse_args(argv)
    try:
        engine = resolve_engine(args.engine)
        if args.smoke_test:
            code, message = smoke_test(engine)
            if sys.stdout is not None:
                print(message)
            return code
        import tkinter as tk
        root = tk.Tk()
        app = Application(root, engine)
        try:
            root.mainloop()
        finally:
            app.transport.close(force=True)
            app.transport.finished.wait(7)
        return 1 if app.exit_error else 0
    except Exception as exc:
        if sys.stderr is not None:
            print(f"nvclean: {exc}", file=sys.stderr)
        if not args.smoke_test:
            try:
                from tkinter import messagebox
                messagebox.showerror("nvclean — não foi possível iniciar", str(exc))
            except Exception:
                pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
