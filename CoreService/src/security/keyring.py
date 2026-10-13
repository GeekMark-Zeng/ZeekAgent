"""Use system credential facilities only, with no plaintext or password fallback."""

import asyncio
from typing import Protocol

import keyring
from cryptography.fernet import Fernet
from keyring.backend import KeyringBackend
from keyring.backends.chainer import ChainerBackend

from zeekagent.domain.errors import ErrorCode, ServiceError

SYSTEM_BACKENDS = frozenset(
    {
        ("keyring.backends.Windows", "WinVaultKeyring"),
        ("keyring.backends.macOS", "Keyring"),
        ("keyring.backends.SecretService", "Keyring"),
        ("keyring.backends.kwallet", "DBusKeyring"),
        ("keyring.backends.kwallet", "DBusKeyringKWallet4"),
        ("keyring.backends.libsecret", "Keyring"),
    }
)


class KeyVault(Protocol):
    async def read(self, key_id: str) -> bytes | None: ...
    async def create(self, key_id: str) -> bytes: ...


def unavailable() -> ServiceError:
    return ServiceError(
        ErrorCode.SYSTEM_KEYRING_UNAVAILABLE,
        "A supported system keyring is unavailable. Repair it or use an environment reference.",
        503,
    )


class SystemKeyVault:
    service_name = "ZeekAgent.CoreService"

    def _backend(self) -> KeyringBackend:
        try:
            selected = keyring.get_keyring()
            candidates = selected.backends if isinstance(selected, ChainerBackend) else [selected]
            for backend in candidates:
                identity = (type(backend).__module__, type(backend).__name__)
                if identity in SYSTEM_BACKENDS and backend.priority > 0:
                    return backend
        except Exception:
            raise unavailable() from None
        raise unavailable()

    def _read(self, key_id: str) -> bytes | None:
        try:
            value = self._backend().get_password(self.service_name, key_id)
            if value is None:
                return None
            encoded = value.encode("ascii")
            Fernet(encoded)
            return encoded
        except Exception:
            raise unavailable() from None

    async def read(self, key_id: str) -> bytes | None:
        return await asyncio.to_thread(self._read, key_id)

    def _create(self, key_id: str) -> bytes:
        existing = self._read(key_id)
        if existing is not None:
            return existing
        try:
            value = Fernet.generate_key()
            backend = self._backend()
            backend.set_password(self.service_name, key_id, value.decode("ascii"))
            if backend.get_password(self.service_name, key_id) != value.decode("ascii"):
                raise unavailable()
            return value
        except Exception:
            raise unavailable() from None

    async def create(self, key_id: str) -> bytes:
        return await asyncio.to_thread(self._create, key_id)
