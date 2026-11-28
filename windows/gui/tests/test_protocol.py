# SPDX-License-Identifier: GPL-3.0-or-later
import json
import unittest

from windows.gui.protocol import (
    CommandTimeout, MAX_LINE, METHODS, ProtocolError, RpcState, decode_line, request_line,
    validate_devices, validate_state,
)
from windows.gui.tests.fixtures import HELLO, device, error, line, response, running, state
from windows.gui.viewmodel import controls, device_choices, selected_id, state_text


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.rpc = RpcState(clock=lambda: self.now)

    def ready(self):
        request_id, _ = self.rpc.request("hello")
        self.rpc.receive(response(request_id, HELLO))

    def test_utf8_and_crlf(self):
        raw = line({"v": 1, "text": "Microfone com ç e ã"})
        self.assertIn("ç", decode_line(raw)["text"])
        self.assertEqual(decode_line(raw[:-1] + b"\r\n")["v"], 1)

    def test_isolated_surrogates_rejected_in_all_received_strings_and_keys(self):
        for char in ("\ud800", "\udfff", "prefix\ud800suffix"):
            for value in ({"v": 1, "text": char}, {"v": 1, char: "value"},
                          {"v": 1, "nested": [{"key": char}]},
                          {"v": 1, "nested": [{char: "value"}]}):
                with self.subTest(value=ascii(value)), self.assertRaises(ProtocolError):
                    decode_line((json.dumps(value, ensure_ascii=True) + "\n").encode("ascii"))

    def test_receive_rejects_surrogate_endpoint_without_applying_state(self):
        self.ready()
        self.rpc.apply(state(1))
        raw = (json.dumps({"v": 1, "event": "state", "seq": 1,
                           "state": state(2, mic_id="\ud800")}, ensure_ascii=True) + "\n").encode("ascii")
        with self.assertRaises(ProtocolError):
            self.rpc.receive(raw)
        self.assertEqual(self.rpc.snapshot["revision"], 1)

    def test_serialize_surrogates_is_protocol_error_including_keys(self):
        for params in ({"mic_id": "\ud800", "output_id": "cable"},
                       {"mic_id": "mic", "output_id": "\udfff"},
                       {"mic_id": "mic", "output_id": "cable", "\ud800": "value"}):
            with self.subTest(params=ascii(params)), self.assertRaises(ProtocolError):
                request_line(2, "start", params)
        with self.assertRaises(ProtocolError):
            request_line(2, "\ud800", {})

    def test_valid_json_surrogate_pair_and_emoji_roundtrip(self):
        emoji = "\U0001f3a4"
        decoded = decode_line(b'{"v":1,"text":"\\ud83c\\udfa4","\\ud83c\\udfa4":"value"}\n')
        self.assertEqual(decoded["text"], emoji)
        self.assertEqual(decoded[emoji], "value")
        self.ready()
        raw = (json.dumps({"v": 1, "event": "state", "seq": 1,
                           "state": state(1, mic_id=emoji)}, ensure_ascii=True) + "\n").encode("ascii")
        self.rpc.receive(raw)
        serialized = request_line(2, "start", {"mic_id": self.rpc.snapshot["mic_id"], "output_id": "cable"})
        self.assertIn(emoji.encode("utf-8"), serialized)
        self.assertEqual(json.loads(serialized)["params"]["mic_id"], emoji)

    def test_exact_byte_limit_before_lf(self):
        raw = b'{"v":1,"text":""}'
        full = raw[:-2] + b"x" * (MAX_LINE - len(raw)) + raw[-2:] + b"\n"
        self.assertEqual(len(full), MAX_LINE + 1)
        decode_line(full)
        with self.assertRaises(ProtocolError):
            decode_line(full[:-1] + b"x\n")

    def test_hresult_and_warning_objects(self):
        value = state(error=dict(error(), hresult="0x80070005"),
                      warnings=[{"code": "NOT_TESTED", "message": "Áudio não exercitado"}])
        validate_state(value)
        for hresult in (5, "0x8007000f", "0X80070005"):
            with self.assertRaises(ProtocolError):
                validate_state(state(error=dict(error(), hresult=hresult)))
        with self.assertRaises(ProtocolError):
            validate_state(state(warnings=["NOT_TESTED"]))

    def test_snapshot_limits_and_invariants(self):
        invalid = [state(error=dict(error(), message="x" * 129)),
                   state(warnings=[{"code": "NOT_TESTED", "message": "x" * 129}]),
                   state(warnings=[{"code": "NOT_TESTED", "message": "x"}] * 7),
                   state(effect_requested=True, intensity=1),
                   state(phase="waiting_device", source_connected=True, output_connected=False),
                   state(mic_id="x" * 4097),
                   state(metrics=dict(state()["metrics"], queued_ms=2**53))]
        for value in invalid:
            with self.subTest(value=str(value)[:80]), self.assertRaises(ProtocolError):
                validate_state(value)

    def test_oversize_response_compact_error_remains_recoverable(self):
        self.ready()
        request_id, _ = self.rpc.request("devices")
        method, message, _ = self.rpc.receive(line({"v": 1, "id": request_id, "ok": False,
            "error": dict(error("E_INTERNAL"), message="Response exceeds 65536 UTF-8 bytes."),
            "state": state()}))
        self.assertEqual(method, "devices")
        self.assertFalse(message["ok"])
        self.assertTrue(self.rpc.ready)
        self.assertFalse(self.rpc.pending)

    def test_optional_meter_is_validated_without_fake_indicator(self):
        request_id, _ = self.rpc.request("hello")
        hello = dict(HELLO, capabilities=dict(HELLO["capabilities"], events=["state", "meter"]))
        self.rpc.receive(response(request_id, hello))
        meter = {"v": 1, "event": "meter", "seq": 1, "revision": 0,
                 "input_dbfs": None, "output_dbfs": -100}
        self.assertFalse(self.rpc.receive(line(meter))[2])
        meter.update(seq=2, input_dbfs=-101)
        with self.assertRaises(ProtocolError):
            self.rpc.receive(line(meter))

    def test_timeout_queries_status_without_repeating_toggle(self):
        self.ready()
        self.rpc.apply(running())
        command_id, _ = self.rpc.request("toggle")
        self.now = 5
        with self.assertRaises(CommandTimeout):
            self.rpc.check_timeouts()
        self.assertTrue(self.rpc.uncertain)
        self.assertFalse(any(controls(self.rpc, True, "mic", "cable").values()))
        with self.assertRaises(ProtocolError):
            self.rpc.request("toggle")
        status_id, _ = self.rpc.request("status")
        late = self.rpc.receive(response(command_id, running(3, effect_requested=True, intensity=1, enabled=True)))
        self.assertEqual(late, ("late", None, False))
        self.assertFalse(self.rpc.snapshot["enabled"])
        self.rpc.receive(response(status_id, running(3, effect_requested=True, intensity=1, enabled=True)))
        self.assertFalse(self.rpc.uncertain)
        self.assertTrue(self.rpc.snapshot["enabled"])

    def test_status_timeout_after_uncertainty_is_fatal(self):
        self.ready()
        self.rpc.request("toggle")
        self.now = 5
        with self.assertRaises(CommandTimeout):
            self.rpc.check_timeouts()
        self.rpc.request("status")
        self.now = 10
        with self.assertRaises(ProtocolError) as caught:
            self.rpc.check_timeouts()
        self.assertNotIsInstance(caught.exception, CommandTimeout)

    def test_malformed_lines_fail_closed(self):
        invalid = [b"{}", b"{}\n", b"[]\n", b"\xff\n", b'{"v":true}\n',
                   b'{"v":2}\n', b'{"v":1,"v":1}\n', b'{"v":1,"n":NaN}\n',
                   b'{"v":1,"n":Infinity}\n', b'{"v":1,"n":1e999}\n',
                   b"x" * MAX_LINE + b"\n", b'{"v":1}\n{"v":1}\n']
        for raw in invalid:
            with self.subTest(raw=raw[:50]), self.assertRaises(ProtocolError):
                decode_line(raw)

    def test_every_method_and_exact_params(self):
        values = {"mic_id": "mic", "output_id": "cable", "id": "mic", "value": 0.5}
        for method, fields in METHODS.items():
            raw = request_line(1, method, {key: values[key] for key in fields})
            self.assertEqual(json.loads(raw)["method"], method)
            with self.assertRaises(ProtocolError):
                request_line(1, method, {"extra": 1})
        for invalid in (-1, 2, True, float("nan"), float("inf"), "0.5"):
            with self.subTest(value=invalid), self.assertRaises(ProtocolError):
                request_line(1, "intensity", {"value": invalid})
        for request_id in (0, -1, True, "1", 2**53):
            with self.assertRaises(ProtocolError):
                request_line(request_id, "status", {})
        with self.assertRaises(ProtocolError):
            request_line(1, "start", {"mic_id": "", "output_id": "cable"})
        with self.assertRaises(ProtocolError):
            request_line(1, "unknown", {})

    def test_handshake_required(self):
        with self.assertRaises(ProtocolError):
            self.rpc.request("start", {"mic_id": "mic", "output_id": "cable"})
        self.ready()
        self.assertTrue(self.rpc.ready)

    def test_bad_handshake_and_ids(self):
        request_id, _ = self.rpc.request("hello")
        with self.assertRaises(ProtocolError):
            self.rpc.receive(response(request_id, dict(HELLO, protocol_version=2)))
        self.assertFalse(self.rpc.ready)
        with self.assertRaises(ProtocolError):
            self.rpc.receive(response(999, state()))

    def test_handshake_timeout_three_seconds(self):
        self.rpc.request("hello")
        self.now = 2.99
        self.rpc.check_timeouts()
        self.now = 3
        with self.assertRaisesRegex(ProtocolError, "motor"):
            self.rpc.check_timeouts()

    def test_command_timeout_five_seconds_and_duplicate(self):
        self.ready()
        self.rpc.request("status")
        with self.assertRaises(ProtocolError):
            self.rpc.request("status")
        self.now = 4.99
        self.rpc.check_timeouts()
        self.now = 5
        with self.assertRaisesRegex(ProtocolError, "status"):
            self.rpc.check_timeouts()

    def test_state_revisions_and_event_sequences(self):
        self.ready()
        self.rpc.apply(state(4))
        self.assertFalse(self.rpc.apply(state(3)))
        self.assertFalse(self.rpc.apply(state(4)))
        self.assertEqual(self.rpc.snapshot["revision"], 4)
        event = {"v": 1, "event": "state", "seq": 2, "state": running(5)}
        self.assertTrue(self.rpc.receive(line(event))[2])
        event.update(seq=1, state=state(6))
        self.assertFalse(self.rpc.receive(line(event))[2])
        self.assertEqual(self.rpc.snapshot["revision"], 5)
        # Nova sequência não autoriza rollback da revisão.
        event.update(seq=3, state=state(2))
        self.assertFalse(self.rpc.receive(line(event))[2])
        request_id, _ = self.rpc.request("status")
        self.assertFalse(self.rpc.receive(response(request_id, state(4)))[2])

    def test_errors_apply_revisioned_state(self):
        self.ready()
        request_id, _ = self.rpc.request("on")
        self.assertTrue(self.rpc.mutating)
        self.rpc.receive(line({"v": 1, "id": request_id, "ok": False,
                               "error": error(), "state": state(3)}))
        self.assertFalse(self.rpc.mutating)
        self.assertEqual(self.rpc.snapshot["revision"], 3)

    def test_no_optimistic_success_and_disconnect_clears_on(self):
        self.ready()
        self.rpc.apply(running())
        request_id, _ = self.rpc.request("on")
        self.assertFalse(self.rpc.snapshot["enabled"])
        self.rpc.receive(response(request_id, running(3, enabled=True, effect_requested=True, intensity=1)))
        self.assertTrue(self.rpc.snapshot["enabled"])
        self.rpc.disconnected()
        self.assertIsNone(self.rpc.snapshot)
        self.assertFalse(self.rpc.ready)
        self.assertFalse(self.rpc.pending)

    def test_state_validation_rejects_false_on_and_missing_fields(self):
        for invalid in (state(enabled=True), state(available=True), state(intensity=float("nan")),
                        state(last_positive_intensity=0), state(revision=True), state(phase="fake")):
            with self.subTest(state=invalid), self.assertRaises(ProtocolError):
                validate_state(invalid)
        value = state()
        del value["metrics"]
        with self.assertRaises(ProtocolError):
            validate_state(value)

    def test_devices_and_doctor(self):
        self.ready()
        request_id, _ = self.rpc.request("devices")
        self.rpc.receive(response(request_id, {"capture": [device()],
            "render": [device("cable", "render")]}))
        request_id, _ = self.rpc.request("doctor")
        self.rpc.receive(response(request_id, {"ok": True, "checks": [
            {"name": "Áudio", "severity": "warning", "ok": False,
             "code": "NOT_TESTED", "detail": "Sem captura neste teste."}], "state": state()}))
        self.assertEqual(self.rpc.snapshot["phase"], "idle")
        with self.assertRaises(ProtocolError):
            validate_devices({"capture": [device(), device()], "render": []})

    def test_response_extra_fields_and_bad_event(self):
        self.ready()
        request_id, _ = self.rpc.request("status")
        with self.assertRaises(ProtocolError):
            self.rpc.receive(line({"v": 1, "id": request_id, "ok": True,
                                   "result": state(), "extra": True}))
        with self.assertRaises(ProtocolError):
            self.rpc.receive(line({"v": 1, "event": "unknown", "seq": 1, "state": state()}))


class ViewModelTests(unittest.TestCase):
    def test_explicit_selection_including_single_device(self):
        choices = device_choices([device()], "capture")
        self.assertIsNone(selected_id(choices, -1))
        self.assertEqual(selected_id(choices, 0), "fictional-mic")

    def test_unsafe_devices_not_selectable(self):
        choices = device_choices([
            device("a", name="CABLE Output (VB-Audio)"),
            device("b", blocked_reason="mesmo container do destino"),
            device("c", active=False),
        ], "capture")
        for index in range(len(choices)):
            self.assertIsNone(selected_id(choices, index))
        render = device_choices([device("speakers", "render", name="Alto-falantes")], "render")
        self.assertIsNone(selected_id(render, 0))

    def test_start_filter_stop_are_separate(self):
        rpc = RpcState()
        rpc.ready = True
        rpc.apply(state())
        flags = controls(rpc, True, None, "cable")
        self.assertFalse(flags["start"])
        self.assertFalse(flags["filter"])
        flags = controls(rpc, True, "mic", "cable")
        self.assertTrue(flags["start"])
        self.assertFalse(flags["stop"])
        rpc.apply(running())
        flags = controls(rpc, True, "mic", "cable")
        self.assertFalse(flags["start"])
        self.assertTrue(flags["stop"])
        self.assertTrue(flags["filter"])
        self.assertIn("voz sem efeito", state_text(rpc.snapshot))
        rpc.request("on")
        self.assertFalse(controls(rpc, True, "mic", "cable")["filter"])

    def test_disconnected_and_waiting_device(self):
        rpc = RpcState()
        rpc.ready = True
        rpc.apply(state(2, phase="waiting_device", mic_id="mic", output_id="cable"))
        flags = controls(rpc, True, "mic", "cable")
        self.assertTrue(flags["reconnect"])
        self.assertTrue(flags["filter"])
        rpc.disconnected()
        self.assertFalse(any(controls(rpc, False, "mic", "cable").values()))
        self.assertIn("não confirmado", state_text(None))


if __name__ == "__main__":
    unittest.main()
