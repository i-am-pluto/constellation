"""Encrypting vendor credentials at rest with CONSTELLATION_SECRET_KEY (Fernet: AES-128-CBC + HMAC).

The key may be a Fernet key or any passphrase (hashed into one). Without it, nothing is stored: there is no
plaintext fallback. Losing or changing the key means vendors have to be logged in again.
"""

from __future__ import annotations

import base64
import hashlib
import os

from cryptography.fernet import Fernet, InvalidToken

from constellation.integrations.vendors.exceptions import SecretKeyMissing
from constellation.integrations.vendors.models import KEY_ENV


def _fernet() -> Fernet:
    passphrase = os.environ.get(KEY_ENV, "")
    if not passphrase:
        raise SecretKeyMissing()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(passphrase.encode()).digest()))


def encrypt(text: str) -> bytes:
    return _fernet().encrypt(text.encode())


def decrypt(sealed: bytes) -> str:
    fernet = _fernet()
    try:
        return fernet.decrypt(bytes(sealed)).decode()
    except InvalidToken:
        raise ValueError(f"a stored vendor login cannot be decrypted: was {KEY_ENV} changed?") from None


def key_configured() -> bool:
    return bool(os.environ.get(KEY_ENV))
