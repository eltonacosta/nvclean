# SPDX-License-Identifier: GPL-3.0-or-later
"""Controller sem Tk: não substitui smoke de pacote ou teste gráfico real."""
import queue
import threading
import unittest
from unittest.mock import Mock

from windows.gui.main import Application
from windows.gui.protocol import RpcState
from windows.gui.tests.fixtures import HELLO, response, running


class ControllerTests(unittest.TestCase):
    def app(self):
        app = Application.__new__(Application)
        app.root = Mock()
        app.rpc = RpcState()
        request_id, _ = app.rpc.request("hello")
        app.rpc.receive(response(request_id, HELLO))
        app.rpc.apply(running())
        app.transport = Mock()
        app.transport.events = queue.Queue()
        app.transport.overflow = threading.Event()
        app.transport.finished = threading.Event()
        app.transport_ready = True
        app.closing = False
        app.exit_error = False
        app.closed_cleanly = False
        app.slider_timer = None
        app.slider_dirty = False
        app.notice = Mock()
        app.pending_text = Mock()
        app._render = Mock()
        return app

    def test_close_sends_only_shutdown_then_waits_async(self):
        app = self.app()
        app.close()
        sent = app.transport.send.call_args.args[0]
        import json
        self.assertEqual(json.loads(sent)["method"], "shutdown")
        app.transport.close.assert_called_once_with(force=False)
        self.assertTrue(app.closing)
        self.assertTrue(any(p.method == "shutdown" for p in app.rpc.pending.values()))
        app.root.destroy.assert_not_called()

    def test_shutdown_response_is_validated_during_close(self):
        app = self.app()
        app.close()
        request_id = next(key for key, value in app.rpc.pending.items() if value.method == "shutdown")
        from windows.gui.tests.fixtures import state
        app.transport.events.put(("line", response(request_id, state(3))))
        app.transport.events.put(("eof", None))
        app.transport.events.put(("closed", {"forced": False, "exit_code": 0}))
        app._poll()
        self.assertFalse(app.exit_error)
        self.assertTrue(app.closed_cleanly)
        app.root.destroy.assert_called_once()

    def test_eof_clears_confirmed_state_and_disables_control(self):
        app = self.app()
        app.transport.events.put(("eof", None))
        app._poll()
        self.assertTrue(app.exit_error)
        self.assertFalse(app.transport_ready)
        self.assertIsNone(app.rpc.snapshot)
        app.transport.close.assert_called_with(force=True)

    def test_invalid_unicode_command_fails_closed_without_send(self):
        app = self.app()
        app._command("start", {"mic_id": "\ud800", "output_id": "cable"})
        self.assertTrue(app.exit_error)
        self.assertFalse(app.transport_ready)
        self.assertIsNone(app.rpc.snapshot)
        app.transport.send.assert_not_called()
        app.transport.close.assert_called_once_with(force=True)

    def test_invalid_unicode_event_fails_closed(self):
        app = self.app()
        import json
        from windows.gui.tests.fixtures import state
        raw = (json.dumps({"v": 1, "event": "state", "seq": 1,
                           "state": state(3, mic_id="\ud800")}) + "\n").encode("ascii")
        app.transport.events.put(("line", raw))
        app._poll()
        self.assertTrue(app.exit_error)
        self.assertIsNone(app.rpc.snapshot)
        app.transport.close.assert_called_with(force=True)

    def test_slider_debounce_is_120ms(self):
        app = self.app()
        app.setting_slider = False
        app.scale = Mock()
        app.scale.instate.return_value = False
        app.percent = Mock()
        app.percent.get.return_value = 60
        app.root.after.return_value = "timer-1"
        app._slider("60")
        app.root.after.assert_called_with(120, app._send_intensity)
        app._slider("61")
        app.root.after_cancel.assert_called_once_with("timer-1")
        app.transport.send.assert_not_called()

    def test_timeout_sends_status_not_toggle_retry(self):
        app = self.app()
        now = [0]
        app.rpc.clock = lambda: now[0]
        app.rpc.request("toggle")
        now[0] = 5
        app._poll()
        import json
        sent = json.loads(app.transport.send.call_args.args[0])
        self.assertEqual(sent["method"], "status")
        self.assertTrue(app.rpc.uncertain)
        self.assertFalse(app.exit_error)


if __name__ == "__main__":
    unittest.main()
