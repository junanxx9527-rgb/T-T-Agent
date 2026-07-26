from __future__ import annotations

import base64
import ctypes
import json
import os
from pathlib import Path
from typing import Protocol


CREDENTIAL_FILE = "credentials.json"
ALLOWED_CREDENTIALS = (
    "OPENAI_API_KEY",
    "COMPATIBLE_API_KEY",
    "OPENALEX_API_KEY",
    "SEMANTIC_SCHOLAR_API_KEY",
    "NCBI_API_KEY",
)
CRYPTPROTECT_UI_FORBIDDEN = 0x1


class CredentialProtector(Protocol):
    def protect(self, value: bytes) -> bytes: ...

    def unprotect(self, value: bytes) -> bytes: ...


class _DataBlob(ctypes.Structure):
    _fields_ = [
        ("cbData", ctypes.c_uint32),
        ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
    ]


class WindowsDpapiProtector:
    """Current-user Windows DPAPI wrapper with no interactive prompt."""

    def __init__(self) -> None:
        if os.name != "nt":
            raise RuntimeError("Persistent credential storage currently requires Windows")
        self.crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        self.kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.crypt32.CryptProtectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.c_wchar_p,
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(_DataBlob),
        ]
        self.crypt32.CryptProtectData.restype = ctypes.c_int
        self.crypt32.CryptUnprotectData.argtypes = [
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.POINTER(_DataBlob),
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.POINTER(_DataBlob),
        ]
        self.crypt32.CryptUnprotectData.restype = ctypes.c_int
        self.kernel32.LocalFree.argtypes = [ctypes.c_void_p]
        self.kernel32.LocalFree.restype = ctypes.c_void_p

    def protect(self, value: bytes) -> bytes:
        source, source_buffer = _blob(value)
        output = _DataBlob()
        try:
            succeeded = self.crypt32.CryptProtectData(
                ctypes.byref(source),
                "T-T Agent credential",
                None,
                None,
                None,
                CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(output),
            )
            if not succeeded:
                raise ctypes.WinError(ctypes.get_last_error())
            return ctypes.string_at(output.pbData, output.cbData)
        finally:
            _zero_buffer(source_buffer)
            if output.pbData:
                self.kernel32.LocalFree(output.pbData)

    def unprotect(self, value: bytes) -> bytes:
        source, source_buffer = _blob(value)
        output = _DataBlob()
        try:
            succeeded = self.crypt32.CryptUnprotectData(
                ctypes.byref(source),
                None,
                None,
                None,
                None,
                CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(output),
            )
            if not succeeded:
                raise ctypes.WinError(ctypes.get_last_error())
            return ctypes.string_at(output.pbData, output.cbData)
        finally:
            _zero_buffer(source_buffer)
            if output.pbData:
                ctypes.memset(output.pbData, 0, output.cbData)
                self.kernel32.LocalFree(output.pbData)


class CredentialStore:
    """Allowlisted secret store. Plaintext values are never serialized or returned."""

    def __init__(
        self,
        root: str | Path,
        *,
        protector: CredentialProtector | None = None,
    ) -> None:
        self.root = Path(root).expanduser().resolve()
        self.path = self.root / CREDENTIAL_FILE
        self._protector = protector

    def status(self) -> dict[str, dict[str, str | bool]]:
        stored = self._load().get("credentials", {})
        return {
            name: {
                "configured": bool(os.environ.get(name) or stored.get(name)),
                "source": (
                    "environment"
                    if os.environ.get(name)
                    else "windows_dpapi"
                    if stored.get(name)
                    else "none"
                ),
            }
            for name in ALLOWED_CREDENTIALS
        }

    def set(self, name: str, value: str) -> None:
        key = _credential_name(name)
        cleaned = value.strip()
        if not cleaned or len(cleaned) > 10_000:
            raise ValueError("Credential must contain 1 to 10000 characters")
        if any(ord(character) < 32 for character in cleaned):
            raise ValueError("Credential must not contain control characters")
        protected = self._protector_for_use().protect(cleaned.encode("utf-8"))
        payload = self._load()
        credentials = dict(payload.get("credentials", {}))
        credentials[key] = base64.b64encode(protected).decode("ascii")
        self._save(credentials)

    def delete(self, name: str) -> None:
        key = _credential_name(name)
        payload = self._load()
        credentials = dict(payload.get("credentials", {}))
        credentials.pop(key, None)
        self._save(credentials)

    def get(self, name: str) -> str | None:
        key = _credential_name(name)
        environment_value = os.environ.get(key)
        if environment_value:
            return environment_value
        encoded = self._load().get("credentials", {}).get(key)
        if not encoded:
            return None
        try:
            protected = base64.b64decode(encoded, validate=True)
            value = self._protector_for_use().unprotect(protected).decode("utf-8")
        except Exception as exc:
            raise RuntimeError(f"Stored credential cannot be decrypted: {key}") from exc
        return value

    def environment(self) -> dict[str, str]:
        return {
            name: value
            for name in ALLOWED_CREDENTIALS
            if (value := self.get(name)) is not None
        }

    def _protector_for_use(self) -> CredentialProtector:
        if self._protector is None:
            self._protector = WindowsDpapiProtector()
        return self._protector

    def _load(self) -> dict:
        if not self.path.is_file():
            return {"schema_version": "1.0", "protection": "windows_current_user_dpapi", "credentials": {}}
        payload = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema_version") != "1.0":
            raise RuntimeError("Credential store format is unsupported")
        credentials = payload.get("credentials")
        if not isinstance(credentials, dict) or any(
            name not in ALLOWED_CREDENTIALS or not isinstance(value, str)
            for name, value in credentials.items()
        ):
            raise RuntimeError("Credential store contains unsupported entries")
        return payload

    def _save(self, credentials: dict[str, str]) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        payload = {
            "schema_version": "1.0",
            "protection": "windows_current_user_dpapi",
            "credentials": credentials,
        }
        temporary = self.path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(payload, ensure_ascii=True, indent=2) + "\n",
            encoding="ascii",
        )
        temporary.replace(self.path)


def _credential_name(value: str) -> str:
    name = str(value).strip().upper()
    if name not in ALLOWED_CREDENTIALS:
        raise ValueError(f"Credential name is not supported: {name}")
    return name


def _blob(value: bytes) -> tuple[_DataBlob, ctypes.Array]:
    buffer = ctypes.create_string_buffer(value, len(value))
    pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte))
    return _DataBlob(len(value), pointer), buffer


def _zero_buffer(buffer: ctypes.Array) -> None:
    ctypes.memset(ctypes.addressof(buffer), 0, ctypes.sizeof(buffer))
