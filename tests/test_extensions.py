"""Offline tests for signed extension verification. No network, Qt or plugin loading."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from core import extensions  # noqa: E402
from plugins import extensions as plugin  # noqa: E402

KEY = "test-publisher-key"
MANIFEST = {"name": "hello_ext", "version": "1.0",
            "files": {"hello_ext.py": "0" * 64}}


class ExtensionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        extensions.set_root(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def _signed(self, folder: Path, text: str = "print('hello')\n") -> dict:
        import hashlib
        body = dict(MANIFEST)
        body["files"] = {"hello_ext.py": hashlib.sha256(text.encode()).hexdigest()}
        (folder / "hello_ext.py").write_bytes(text.encode("utf-8"))
        return extensions.sign_manifest(body, KEY)

    def test_verification_fails_closed_without_a_publisher_key(self):
        with patch.dict("os.environ", {}, clear=True):
            result = extensions.verify_manifest(MANIFEST)
        self.assertFalse(result["valid"])
        self.assertIn("no publisher key", result["reason"])

    def test_a_signed_manifest_verifies_and_a_tampered_one_does_not(self):
        signed = extensions.sign_manifest(MANIFEST, KEY)
        self.assertTrue(extensions.verify_manifest(signed, KEY)["valid"])
        tampered = {**signed, "version": "2.0"}
        self.assertFalse(extensions.verify_manifest(tampered, KEY)["valid"])
        with self.assertRaises(ValueError):
            extensions.sign_manifest(MANIFEST, "")

    def test_package_install_checks_each_file_digest_and_stages(self):
        package = Path(self.tmp.name) / "package"
        package.mkdir()
        signed = self._signed(package)
        with patch.dict("os.environ", {"SANTO_EXTENSION_KEY": KEY}):
            check = extensions.verify_package(package, signed)
            self.assertTrue(check["valid"])
            result = extensions.install(package, signed)
        self.assertTrue(result["valid"])
        self.assertFalse(result["loaded"])
        self.assertEqual(len(extensions.catalog()), 1)
        self.assertIn("signature_verified", str(extensions.catalog()))

    def test_package_rejects_a_changed_file(self):
        package = Path(self.tmp.name) / "package"
        package.mkdir()
        signed = self._signed(package)
        (package / "hello_ext.py").write_text("print('evil')\n", encoding="utf-8")
        with patch.dict("os.environ", {"SANTO_EXTENSION_KEY": KEY}):
            result = extensions.verify_package(package, signed)
        self.assertFalse(result["valid"])
        self.assertIn("digest", result["reason"])

    def test_unsafe_paths_are_rejected(self):
        bad = dict(MANIFEST, files={"../evil.py": "0" * 64})
        signed = extensions.sign_manifest(bad, KEY)
        self.assertFalse(extensions.verify_manifest(signed, KEY)["valid"])

    def test_plugin_verify_and_status_do_not_claim_loading(self):
        import json
        signed = extensions.sign_manifest(MANIFEST, KEY)
        with patch.dict("os.environ", {"SANTO_EXTENSION_KEY": KEY}):
            text = plugin.run({"action": "verify", "manifest": json.dumps(signed)})
            status = plugin.run({"action": "status"})
        self.assertIn("status=done", text)
        self.assertIn("loaded=0", status)

    def test_plugin_install_is_always_confirm_gated(self):
        import json
        package = Path(self.tmp.name) / "package"
        package.mkdir()
        signed = self._signed(package)
        with patch.dict("os.environ", {"SANTO_EXTENSION_KEY": KEY}), \
                patch("core.confirm.request", side_effect=lambda **kw: "[CONFIRMATION_PENDING]"):
            text = plugin.run({"action": "install", "manifest": json.dumps(signed),
                               "path": str(package)})
        self.assertIn("CONFIRMATION_PENDING", text)
        self.assertEqual(extensions.catalog(), [])


if __name__ == "__main__":
    unittest.main()
