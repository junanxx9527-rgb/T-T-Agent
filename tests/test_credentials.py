from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tt_agent.credentials import CredentialStore, WindowsDpapiProtector


class FakeProtector:
    def protect(self, value: bytes) -> bytes:
        return b"protected:" + value[::-1]

    def unprotect(self, value: bytes) -> bytes:
        if not value.startswith(b"protected:"):
            raise ValueError("invalid protected value")
        return value.removeprefix(b"protected:")[::-1]


class CredentialStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.store = CredentialStore(self.root, protector=FakeProtector())

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_persists_only_protected_allowlisted_values(self) -> None:
        secret = "sk-test-not-plain-text"
        self.store.set("OPENAI_API_KEY", secret)

        serialized = (self.root / "credentials.json").read_text(encoding="ascii")
        self.assertNotIn(secret, serialized)
        self.assertNotIn(secret[::-1], serialized)
        self.assertEqual(secret, self.store.get("OPENAI_API_KEY"))
        self.assertEqual("windows_dpapi", self.store.status()["OPENAI_API_KEY"]["source"])

    def test_environment_value_takes_precedence_without_being_persisted(self) -> None:
        self.store.set("OPENAI_API_KEY", "stored-value")
        with patch.dict(os.environ, {"OPENAI_API_KEY": "environment-value"}):
            self.assertEqual("environment-value", self.store.get("OPENAI_API_KEY"))
            self.assertEqual("environment", self.store.status()["OPENAI_API_KEY"]["source"])

    def test_delete_removes_stored_value(self) -> None:
        self.store.set("OPENALEX_API_KEY", "openalex-secret")
        self.store.delete("OPENALEX_API_KEY")

        self.assertIsNone(self.store.get("OPENALEX_API_KEY"))
        self.assertFalse(self.store.status()["OPENALEX_API_KEY"]["configured"])

    def test_rejects_unknown_or_control_character_credentials(self) -> None:
        with self.assertRaisesRegex(ValueError, "not supported"):
            self.store.set("UNSAFE_TOKEN", "value")
        with self.assertRaisesRegex(ValueError, "control"):
            self.store.set("OPENAI_API_KEY", "line1\nline2")

    @unittest.skipUnless(os.name == "nt", "Windows DPAPI is Windows-only")
    def test_real_windows_dpapi_round_trip(self) -> None:
        protector = WindowsDpapiProtector()
        secret = b"tt-agent-dpapi-round-trip"

        protected = protector.protect(secret)

        self.assertNotEqual(secret, protected)
        self.assertEqual(secret, protector.unprotect(protected))


if __name__ == "__main__":
    unittest.main()
