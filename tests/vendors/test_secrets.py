from __future__ import annotations

import pytest

from constellation.integrations.vendors.exceptions import SecretKeyMissing
from constellation.integrations.vendors.secrets import decrypt, encrypt


def test_encrypt_roundtrip(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "a long passphrase that is not a fernet key")
    sealed = encrypt("plain-vendor-secret")
    assert b"vendor-secret" not in sealed and decrypt(sealed) == "plain-vendor-secret"


def test_refuses_without_key(monkeypatch):
    monkeypatch.delenv("CONSTELLATION_SECRET_KEY", raising=False)
    with pytest.raises(SecretKeyMissing, match="CONSTELLATION_SECRET_KEY"):
        encrypt("x")
    with pytest.raises(SecretKeyMissing):
        decrypt(b"x")


def test_wrong_key_cannot_decrypt(monkeypatch):
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "one")
    sealed = encrypt("x")
    monkeypatch.setenv("CONSTELLATION_SECRET_KEY", "two")
    with pytest.raises(ValueError, match="cannot be decrypted"):
        decrypt(sealed)
