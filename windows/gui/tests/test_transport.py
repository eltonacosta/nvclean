# SPDX-License-Identifier: GPL-3.0-or-later
import importlib
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from windows.gui.protocol import RpcState
from windows.gui.tests.fixtures import HELLO
from windows.gui.transport import EngineTransport, resolve_engine


class FakeJob:
    """Somente teste: substitui o Job Windows, sem prometer testá-lo."""
    def __init__(self):
        self.assigned = None
        self.closed = False

    def assign(self, process):
        self.assigned = process

    def close(self):
        self.closed = True


class TransportTests(unittest.TestCase):
    def launch(self, mode="normal", job=None):
        self.child = None
        fake_job = job or FakeJob()
        script = Path(__file__).with_name("fake_engine.py")

        def factory(args, **kwargs):
            self.assertEqual(args[1:], ["serve", "--stdio"])
            self.assertFalse(kwargs["shell"])
            self.child = subprocess.Popen([sys.executable, "-B", str(script), mode], **kwargs)
            return self.child

        transport = EngineTransport(Path(sys.executable).resolve(),
                                    job_factory=lambda: fake_job, popen_factory=factory)
        self.addCleanup(self.cleanup, transport)
        transport.start()
        return transport, fake_job

    @staticmethod
    def cleanup(transport):
        transport.close(force=True)
        transport.finished.wait(5)

    def next_event(self, transport, kind, timeout=5):
        deadline = time.monotonic() + timeout
        seen = []
        while time.monotonic() < deadline:
            try:
                event = transport.events.get(timeout=max(0.01, deadline - time.monotonic()))
            except queue.Empty:
                break
            seen.append(event[0])
            if event[0] == kind:
                return event[1]
        self.fail(f"Evento {kind} ausente; recebidos: {seen}")

    def test_real_pipe_handshake_and_graceful_shutdown(self):
        transport, job = self.launch()
        self.next_event(transport, "connected")
        self.assertIsNotNone(job.assigned)
        rpc = RpcState()
        request_id, raw = rpc.request("hello")
        transport.send(raw)
        self.assertEqual(rpc.receive(self.next_event(transport, "line"))[1]["result"], HELLO)
        _, raw = rpc.request("shutdown")
        transport.send(raw)
        transport.close()
        self.assertEqual(rpc.receive(self.next_event(transport, "line"))[0], "shutdown")
        closed = self.next_event(transport, "closed")
        self.assertEqual(closed, {"forced": False, "exit_code": 0})
        self.assertTrue(transport.finished.wait(2))
        self.assertIsNotNone(self.child.poll())
        self.assertTrue(job.closed)

    def test_failed_job_assignment_never_connects(self):
        class RefusingJob(FakeJob):
            def assign(self, process):
                raise OSError("Simulação: atribuição recusada")

        transport, job = self.launch(job=RefusingJob())
        self.assertIn("isolado", self.next_event(transport, "error"))
        self.assertTrue(self.next_event(transport, "closed")["forced"])
        self.assertIsNotNone(self.child.poll())
        self.assertTrue(job.closed)

    def test_oversize_and_partial_eof_are_errors(self):
        for mode in ("oversize", "partial"):
            with self.subTest(mode=mode):
                transport, _ = self.launch(mode)
                self.next_event(transport, "connected")
                transport.send(RpcState().request("hello")[1])
                self.assertIn("Linha", self.next_event(transport, "error"))
                self.assertTrue(self.next_event(transport, "closed")["forced"])
                self.assertTrue(transport.finished.wait(2))

    def test_force_kills_only_owned_hanging_child(self):
        transport, job = self.launch("hang")
        self.next_event(transport, "connected")
        transport.send(RpcState().request("hello")[1])
        transport.close(force=True)
        self.assertTrue(self.next_event(transport, "closed")["forced"])
        self.assertTrue(job.closed)
        self.assertIsNotNone(self.child.poll())

    def test_eof_without_shutdown_is_not_success(self):
        transport, _ = self.launch()
        self.next_event(transport, "connected")
        self.child.terminate()
        self.next_event(transport, "eof")
        transport.close(force=True)
        self.assertTrue(self.next_event(transport, "closed")["forced"])

    def test_graceful_deadline_forces_hanging_owned_child_after_three_seconds(self):
        transport, job = self.launch("hang")
        self.next_event(transport, "connected")
        transport.send(RpcState().request("hello")[1])
        started = time.monotonic()
        transport.close()
        self.assertTrue(self.next_event(transport, "closed", timeout=7)["forced"])
        self.assertGreaterEqual(time.monotonic() - started, 2.9)
        self.assertTrue(transport.finished.wait(2))
        self.assertTrue(job.closed)
        self.assertIsNotNone(self.child.poll())
        self.assertFalse(any(t.is_alive() and t.name in {"nvclean-reader", "nvclean-writer"}
                             for t in threading.enumerate()))

    def test_nonwindows_fails_closed_before_subprocess(self):
        if os.name == "nt":
            self.skipTest("Teste específico da recusa fora do Windows.")
        with patch("windows.gui.transport.subprocess.Popen") as popen:
            transport = EngineTransport(Path(sys.executable).resolve(), popen_factory=popen)
            transport.start()
            self.assertTrue(transport.finished.wait(2))
            popen.assert_not_called()
            self.assertEqual(transport.events.get_nowait()[0], "error")


class ResolverTests(unittest.TestCase):
    def test_explicit_source_path_only_absolute_exact_name(self):
        with tempfile.TemporaryDirectory(prefix="nvclean-gui-", dir="/tmp/opencode" if os.name != "nt" else None) as tmp:
            engine = Path(tmp) / "nvclean-engine.exe"
            engine.write_bytes(b"fictional test file; never executed")
            self.assertEqual(resolve_engine(str(engine)), engine.resolve())
            with self.assertRaises(ValueError):
                resolve_engine("nvclean-engine.exe")
            other = Path(tmp) / "other.exe"
            other.write_bytes(b"fictional")
            with self.assertRaises(ValueError):
                resolve_engine(str(other))
            with self.assertRaises(FileNotFoundError):
                resolve_engine(str(Path(tmp) / "absent" / "nvclean-engine.exe"))

    def test_frozen_sibling_and_no_override(self):
        with tempfile.TemporaryDirectory(prefix="nvclean-gui-") as tmp:
            root = Path(tmp)
            (root / "nvclean-engine.exe").write_bytes(b"fictional")
            with patch.object(sys, "frozen", True, create=True), patch.object(
                    sys, "executable", str(root / "nvclean-app.exe")):
                self.assertEqual(resolve_engine(), root / "nvclean-engine.exe")
                with self.assertRaises(ValueError):
                    resolve_engine(str(root / "nvclean-engine.exe"))

    def test_import_has_no_tk_or_subprocess_side_effect(self):
        with patch("subprocess.Popen") as popen:
            before = set(sys.modules)
            import windows.gui.main as main
            importlib.reload(main)
            popen.assert_not_called()
            self.assertNotIn("tkinter", set(sys.modules) - before)


if __name__ == "__main__":
    unittest.main()
