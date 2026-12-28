"""Authenticated encryption for worker-readable credentials."""
import base64
import json
from secrets import token_bytes

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from backend.config import Settings
from backend.models import AuthProfile


class VaultUnavailable(Exception):
    pass


def cipher(settings: Settings, version: int) -> AESGCM:
    if not settings.profile_key or settings.profile_key_version != version:
        raise VaultUnavailable
    try:
        key = base64.b64decode(settings.profile_key.get_secret_value(), validate=True)
        if len(key) != 32:
            raise VaultUnavailable
        return AESGCM(key)
    except ValueError:
        raise VaultUnavailable from None


def context(profile: AuthProfile, purpose: str) -> bytes:
    # Bind ciphertext to its owner, destination, revision and use, even after a database copy.
    return json.dumps([
        purpose, profile.user_id, profile.id, profile.kind, profile.url,
        sorted(profile.methods), profile.version, profile.key_version,
    ], separators=(",", ":")).encode()


def seal(profile: AuthProfile, settings: Settings, value: dict, purpose: str = "profile") -> bytes:
    nonce = token_bytes(12)
    payload = json.dumps(value, allow_nan=False, separators=(",", ":")).encode()
    return nonce + cipher(settings, profile.key_version).encrypt(nonce, payload, context(profile, purpose))


def unseal(profile: AuthProfile, settings: Settings, encrypted: bytes, purpose: str = "profile") -> dict:
    try:
        payload = cipher(settings, profile.key_version).decrypt(
            encrypted[:12], encrypted[12:], context(profile, purpose),
        )
        return json.loads(payload)
    except (ValueError, InvalidTag, TypeError):
        raise VaultUnavailable from None
