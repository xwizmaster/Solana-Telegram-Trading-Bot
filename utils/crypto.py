"""
Private key encryption utilities using Fernet symmetric encryption.

Encrypts wallet private keys at rest in the database. The encryption key
is read from the WALLET_ENCRYPTION_KEY environment variable and must
be kept secret — losing it means losing access to all stored wallets.
"""

import os
import base64
import hashlib
import logging

from cryptography.fernet import Fernet, InvalidToken

logger = logging.getLogger(__name__)

_fernet: Fernet | None = None


def _get_fernet() -> Fernet:
    """Lazily initialise and return the Fernet cipher."""
    global _fernet
    if _fernet is not None:
        return _fernet

    raw_key = os.getenv("WALLET_ENCRYPTION_KEY", "")
    if not raw_key:
        raise RuntimeError(
            "WALLET_ENCRYPTION_KEY is not set. "
            "Cannot encrypt/decrypt private keys without it."
        )

    # Fernet requires a 32-byte url-safe base64 key.  Derive one from
    # the arbitrary-length env var so operators don't need to supply a
    # perfectly formatted key.
    derived = hashlib.sha256(raw_key.encode()).digest()
    fernet_key = base64.urlsafe_b64encode(derived)
    _fernet = Fernet(fernet_key)
    return _fernet


def encrypt_private_key(plaintext: str) -> str:
    """Encrypt a private key string, returning a Fernet token (str)."""
    return _get_fernet().encrypt(plaintext.encode()).decode()


def decrypt_private_key(ciphertext: str) -> str:
    """Decrypt a Fernet-encrypted private key back to plaintext."""
    return _get_fernet().decrypt(ciphertext.encode()).decode()


def is_encrypted(value: str) -> bool:
    """Heuristic check: Fernet tokens are base64 and start with 'gAAAAA'."""
    return value.startswith("gAAAAA")
