"""The app's keys, set by hand in Parameter Store (decision 0002). The form reads its
keys when a request first needs them, never at start (decision 0010); the console reads
its session key at start too, so a missing one fails its start."""

from enum import StrEnum
from typing import Protocol

# Every key is at least this long; `Secrets.get` refuses a shorter one, so no caller
# checks a length.
KEY_MIN_BYTES = 32

# The `SecretsUnavailable` codes for a value that is set but unusable: a setup error,
# not an outage (the form logs them at ERROR).
UNUSABLE_NOT_BASE64 = "SecretNotBase64"
UNUSABLE_EMPTY = "SecretEmpty"
UNUSABLE_TOO_SHORT = "SecretTooShort"
UNUSABLE_CODES = frozenset({UNUSABLE_NOT_BASE64, UNUSABLE_EMPTY, UNUSABLE_TOO_SHORT})


class SecretName(StrEnum):
    HASH_KEY = "hash-key"  # keyed hashes for rate limits and submission tokens (form)
    FORM_KEY = "form-key"  # signs the public form's __Host-received cookie (form only)
    SESSION_KEY = "session-key"  # signs the console's sign-in state and CSRF tokens (console only)


class Secrets(Protocol):
    def get(self, name: SecretName) -> bytes:
        """The key's bytes, at least `KEY_MIN_BYTES` of them. `SecretMissing`;
        `SecretsUnavailable`, with one of `UNUSABLE_CODES` for a value that is set but
        unusable (not base64, empty, or shorter than `KEY_MIN_BYTES`)."""
        ...
