from cryptography.fernet import Fernet, InvalidToken


def generate_encryption_key() -> str:
    """Return a new URL-safe base64-encoded 32-byte Fernet key."""
    return Fernet.generate_key().decode("ascii")


def mask_secret(value: str | None) -> str | None:
    """Return a masked display hint without exposing raw credentials."""
    if not value:
        return None
    stripped = value.strip()
    if len(stripped) < 10:
        return "***"
    prefix_len = min(6, len(stripped) - 4)
    return f"{stripped[:prefix_len]}***{stripped[-4:]}"


class SecretCipher:
    """Symmetric Fernet cipher for encrypting BOT_TOKEN and supplier API keys at rest."""

    def __init__(self, key: str) -> None:
        raw_key = key.strip().encode("ascii")
        try:
            self._fernet = Fernet(raw_key)
        except (ValueError, TypeError) as exc:
            raise ValueError("Invalid APP_ENCRYPTION_KEY; expected a 32-byte Fernet key.") from exc

    def encrypt(self, plaintext: str) -> str:
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("Unable to decrypt secret with current APP_ENCRYPTION_KEY.") from exc
