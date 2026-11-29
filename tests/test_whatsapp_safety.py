"""Personal WhatsApp must never be typed into blind.

Offline tests: no Qt, no network, no WhatsApp window. The desktop keystroke
sender is patched to fail if anything calls it.
Run: python tests/test_whatsapp_safety.py
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

from actions import send_message  # noqa: E402
from plugins import _whatsapp_core as wa  # noqa: E402


class FakeTransport:
    def __init__(self, sent=True, failure=""):
        self.sent = sent
        self.failure = failure
        self.calls = []

    def send_message_to(self, receiver, message):
        self.calls.append((receiver, message))
        return self.sent, self.failure


class WhatsAppSafetyTests(unittest.TestCase):
    def setUp(self):
        wa.clear_transport()

    def tearDown(self):
        wa.clear_transport()

    def test_no_driver_refuses_without_typing_blind(self):
        with patch.object(send_message, "_desktop_send",
                          side_effect=AssertionError("blind typing happened")) as blind:
            result = send_message._send_whatsapp("Ada", "hello")
        self.assertTrue(result.startswith("status=failed "), result)
        self.assertIn("no verified WhatsApp driver", result)
        blind.assert_not_called()

    def test_transport_failure_does_not_fall_back_to_blind_typing(self):
        wa.install_transport(FakeTransport(False, "the wrong conversation was open"))
        with patch.object(send_message, "_desktop_send",
                          side_effect=AssertionError("blind typing happened")) as blind:
            result = send_message._send_whatsapp("Ada", "hello")
        self.assertTrue(result.startswith("status=failed "), result)
        self.assertIn("the wrong conversation was open", result)
        blind.assert_not_called()

    def test_verified_transport_can_report_a_checked_send(self):
        driver = FakeTransport(True, "")
        wa.install_transport(driver)
        with patch.object(send_message, "_desktop_send",
                          side_effect=AssertionError("blind typing happened")) as blind:
            result = send_message._send_whatsapp("Ada", "hello")
        self.assertTrue(result.startswith("status=done "), result)
        self.assertEqual(driver.calls, [("Ada", "hello")])
        blind.assert_not_called()

    def test_invalid_transport_is_rejected(self):
        with self.assertRaises(ValueError):
            wa.install_transport(object())
        transport, why = wa.get()
        self.assertIsNone(transport)
        self.assertIn("no verified WhatsApp driver", why)


if __name__ == "__main__":
    unittest.main(verbosity=2)
