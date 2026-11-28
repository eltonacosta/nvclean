# SPDX-License-Identifier: GPL-3.0-or-later
"""Transporte binário: nenhuma chamada de Tk, nenhum comando via shell."""
from __future__ import annotations

import os
from pathlib import Path
import queue
import subprocess
import sys
import threading

try:  # pacote (-m) e script/PyInstaller (main.py)
    from .job import WindowsJob
    from .protocol import MAX_LINE
except ImportError:
    from job import WindowsJob
    from protocol import MAX_LINE


def resolve_engine(explicit=None):
    """Não pesquisa cwd, PATH nem variáveis de ambiente.

    Empacotado: irmão de nvclean-app.exe. Fonte: build Windows do checkout,
    ou --engine com caminho absoluto explícito, somente em modo fonte.
    """
    frozen = bool(getattr(sys, "frozen", False))
    if explicit is not None:
        if frozen:
            raise ValueError("--engine é permitido somente na execução a partir do fonte.")
        candidate = Path(explicit)
        if not candidate.is_absolute():
            raise ValueError("--engine requer caminho absoluto para nvclean-engine.exe.")
    elif frozen:
        candidate = Path(sys.executable).resolve().parent / "nvclean-engine.exe"
    else:
        candidate = (Path(__file__).resolve().parents[2] / "windows" / "build" /
                     "Release" / "nvclean-engine.exe")
    candidate = candidate.resolve()
    if not candidate.is_file():
        raise FileNotFoundError(f"Motor não encontrado: {candidate}")
    if candidate.name.lower() != "nvclean-engine.exe":
        raise ValueError("O motor deve se chamar nvclean-engine.exe.")
    return candidate


class EngineTransport:
    """Dono exclusivo do filho e de seu Job Object.

    start/send/close não aguardam I/O. A UI consome events usando after.
    Fábricas injetáveis existem só para testes sem Windows/áudio.
    """

    def __init__(self, engine, *, job_factory=WindowsJob, popen_factory=subprocess.Popen):
        self.engine = Path(engine)
        if not self.engine.is_absolute():
            raise ValueError("O caminho do motor deve ser absoluto.")
        self.job_factory = job_factory
        self.popen_factory = popen_factory
        self.events = queue.Queue(maxsize=256)
        self.writes = queue.Queue(maxsize=64)
        self.closing = threading.Event()
        self.force = threading.Event()
        self.overflow = threading.Event()
        self.finished = threading.Event()
        self.thread = None

    def _post(self, kind, value=None):
        try:
            self.events.put_nowait((kind, value))
        except queue.Full:
            self.overflow.set()
            self.close(force=True)

    def start(self):
        if self.thread is not None:
            raise RuntimeError("O transporte não pode ser iniciado duas vezes.")
        self.thread = threading.Thread(target=self._supervise, name="nvclean-child", daemon=True)
        self.thread.start()

    def send(self, raw):
        if self.closing.is_set():
            raise OSError("Motor em encerramento.")
        try:
            self.writes.put_nowait(raw)
        except queue.Full as exc:
            self.close(force=True)
            raise OSError("Fila de comandos do motor cheia.") from exc

    def close(self, *, force=False):
        if force:
            self.force.set()
        self.closing.set()
        try:
            self.writes.put_nowait(None)
        except queue.Full:
            self.force.set()

    def _read(self, process):
        try:
            while True:
                raw = process.stdout.readline(MAX_LINE + 2)
                if not raw:
                    self._post("eof")
                    return
                if len(raw) - 1 > MAX_LINE or not raw.endswith(b"\n"):
                    self._post("error", "Linha incompleta ou maior que 64 KiB no motor.")
                    self.close(force=True)
                    return
                self._post("line", raw)
                if self.closing.is_set() and self.force.is_set():
                    return
        except (OSError, ValueError) as exc:
            if not self.closing.is_set():
                self._post("error", f"Falha de leitura do motor: {exc}")
                self.close(force=True)

    def _write(self, process):
        try:
            while True:
                raw = self.writes.get()
                if raw is None or self.force.is_set():
                    break
                remaining = memoryview(raw)
                while remaining:
                    count = process.stdin.write(remaining)
                    if not count:
                        raise OSError("Escrita incompleta no motor.")
                    remaining = remaining[count:]
                process.stdin.flush()
        except (OSError, ValueError) as exc:
            if not self.closing.is_set():
                self._post("error", f"Falha de escrita no motor: {exc}")
                self.close(force=True)
        finally:
            try:
                process.stdin.close()
            except OSError:
                pass

    def _supervise(self):
        process = job = None
        readers = []
        forced = False
        exit_code = None
        try:
            job = self.job_factory()  # KILL_ON_JOB_CLOSE configurado antes do filho
            if self.closing.is_set():
                return
            process = self.popen_factory(
                [str(self.engine), "serve", "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL, bufsize=0, shell=False,
                cwd=str(self.engine.parent), close_fds=True,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            # Nenhum hello/start pode ser escrito antes desta atribuição ter sucesso.
            job.assign(process)
            if self.closing.is_set():
                self.force.set()
            else:
                for name, target in (("reader", self._read), ("writer", self._write)):
                    thread = threading.Thread(target=target, args=(process,),
                                              name=f"nvclean-{name}", daemon=True)
                    thread.start()
                    readers.append(thread)
                self._post("connected")
            self.closing.wait()
            if not self.force.is_set():
                try:
                    exit_code = process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.force.set()
            if self.force.is_set():
                forced = True
                job.close()  # encerra exclusivamente os processos deste Job
                if process.poll() is None:
                    process.kill()  # somente o próprio filho, nunca nome/PID externo
                exit_code = process.wait(timeout=3)
        except Exception as exc:
            self._post("error", f"Não foi possível manter o motor isolado: {exc}")
            forced = True
        finally:
            # Libera writer mesmo quando a criação/atribuição do Job falhou.
            self.close(force=forced)
            if job is not None:
                job.close()
            if process is not None:
                if process.poll() is None:
                    forced = True
                    process.kill()
                try:
                    exit_code = process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self._post("error", "O motor filho não confirmou o encerramento.")
                # Kill/EOF desbloqueiam as threads antes de fechar seus handles.
                for thread in readers:
                    thread.join(timeout=0.5)
                for pipe in (process.stdin, process.stdout):
                    if pipe is not None:
                        try:
                            pipe.close()
                        except OSError:
                            pass
            self._post("closed", {"forced": forced, "exit_code": exit_code})
            self.finished.set()
