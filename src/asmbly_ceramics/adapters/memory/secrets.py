"""`Secrets` in memory: fixed, made-up bytes per name, 32 by default."""

import hashlib

from asmbly_ceramics.ports.errors import SecretMissing, SecretsUnavailable
from asmbly_ceramics.ports.secrets import KEY_MIN_BYTES, UNUSABLE_EMPTY, UNUSABLE_TOO_SHORT, SecretName


class MemorySecrets:
    def __init__(self) -> None:
        # Distinct per name, so a test can tell which key signed what.
        self._values = {name: hashlib.sha256(b"memory-" + name.encode()).digest() for name in SecretName}
        self.fail_with: Exception | None = None

    def get(self, name: SecretName) -> bytes:
        if self.fail_with is not None:
            raise self.fail_with
        if name not in self._values:
            raise SecretMissing(name)
        value = self._values[name]
        if not value:  # as `SsmSecrets` does
            raise SecretsUnavailable(UNUSABLE_EMPTY)
        if len(value) < KEY_MIN_BYTES:
            raise SecretsUnavailable(UNUSABLE_TOO_SHORT)
        return value

    def set(self, name: SecretName, value: bytes) -> None:
        self._values[name] = value

    def remove(self, name: SecretName) -> None:
        self._values.pop(name, None)
