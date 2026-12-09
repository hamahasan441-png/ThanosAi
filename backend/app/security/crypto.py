"""Cryptographic primitives. Nothing here is a home-made algorithm.

- Passwords: scrypt (RFC 7914) from the standard library, memory-hard.
- MFA: TOTP (RFC 6238) over HMAC-SHA1, the algorithm authenticator apps use.
- Secrets at rest: AES-256-GCM from ``cryptography`` with versioned keys.
- Message signing: HMAC-SHA256 only; other digests are refused.
- Comparisons of secrets and digests use ``hmac.compare_digest``.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

# Algorithm allowlist. Anything else is refused rather than negotiated.
HMAC_ALGORITHMS = {"sha256": hashlib.sha256}
PASSWORD_SCHEME = "scrypt"
# scrypt cost: N=2^15, r=8, p=1 uses 32 MiB and takes ~50-100 ms per check.
SCRYPT_N, SCRYPT_R, SCRYPT_P = 2**15, 8, 1
SCRYPT_MAXMEM = 64 * 1024 * 1024
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 256


class CryptoError(ValueError):
    pass


def token(nbytes: int = 32) -> str:
    """URL-safe random token from the OS CSPRNG."""
    return secrets.token_urlsafe(nbytes)


def sha256_hex(data: bytes | str) -> str:
    raw = data.encode() if isinstance(data, str) else data
    return hashlib.sha256(raw).hexdigest()


def equal(a: str | bytes, b: str | bytes) -> bool:
    """Constant-time equality for secrets and digests."""
    aa = a.encode() if isinstance(a, str) else a
    bb = b.encode() if isinstance(b, str) else b
    return hmac.compare_digest(aa, bb)


def hmac_hex(key: bytes, message: bytes, algorithm: str = "sha256") -> str:
    digest = HMAC_ALGORITHMS.get(algorithm)
    if digest is None:
        raise CryptoError(f"HMAC algorithm {algorithm!r} is not allowed")
    return hmac.new(key, message, digest).hexdigest()


def hmac_verify(key: bytes, message: bytes, signature: str, algorithm: str = "sha256") -> bool:
    try:
        expected = hmac_hex(key, message, algorithm)
    except CryptoError:
        return False
    return equal(expected, signature.strip().lower())


# ------------------------------------------------------------------ passwords
def check_password_policy(password: str) -> None:
    if not isinstance(password, str):
        raise CryptoError("password must be text")
    if len(password) < MIN_PASSWORD_LENGTH:
        raise CryptoError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise CryptoError(f"password must be at most {MAX_PASSWORD_LENGTH} characters")
    if len(set(password)) < 5:
        raise CryptoError("password has too few distinct characters")


def hash_password(password: str, *, n: int = SCRYPT_N) -> str:
    check_password_policy(password)
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(
        password.encode(), salt=salt, n=n, r=SCRYPT_R, p=SCRYPT_P, maxmem=SCRYPT_MAXMEM, dklen=32
    )
    return "$".join(
        [
            PASSWORD_SCHEME,
            str(n),
            str(SCRYPT_R),
            str(SCRYPT_P),
            base64.b64encode(salt).decode(),
            base64.b64encode(dk).decode(),
        ]
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, dk_b64 = encoded.split("$")
        if scheme != PASSWORD_SCHEME:
            return False
        n_i, r_i, p_i = int(n), int(r), int(p)
        if n_i < 2**14 or r_i < 8 or p_i < 1:
            return False  # below the floor this build accepts
        salt, want = base64.b64decode(salt_b64), base64.b64decode(dk_b64)
        got = hashlib.scrypt(
            password.encode()[:1024],
            salt=salt,
            n=n_i,
            r=r_i,
            p=p_i,
            maxmem=SCRYPT_MAXMEM,
            dklen=len(want),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


# A fixed hash so a login for an unknown user costs the same as a real one.
_DUMMY_HASH: str | None = None


def dummy_verify(password: str) -> None:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password("dummy-password-for-timing")
    verify_password(password, _DUMMY_HASH)


# ------------------------------------------------------------------ TOTP
TOTP_STEP = 30
TOTP_DIGITS = 6


def totp_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _b32(secret: str) -> bytes:
    pad = "=" * (-len(secret) % 8)
    return base64.b32decode(secret.upper() + pad)


def totp_at(secret: str, at: float, step: int = TOTP_STEP) -> str:
    counter = int(at // step)
    mac = hmac.new(_b32(secret), struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[offset : offset + 4])[0] & 0x7FFFFFFF) % 10**TOTP_DIGITS
    return str(code).zfill(TOTP_DIGITS)


def totp_verify(secret: str, code: str, at: float | None = None, window: int = 1) -> int | None:
    """Return the matched time step, or None. The caller refuses a reused step."""
    now = time.time() if at is None else at
    code = (code or "").strip()
    if not code.isdigit() or len(code) != TOTP_DIGITS:
        return None
    base = int(now // TOTP_STEP)
    for delta in range(-window, window + 1):
        step = base + delta
        if equal(totp_at(secret, step * TOTP_STEP), code):
            return step
    return None


def totp_uri(secret: str, account: str, issuer: str = "THANOS AI") -> str:
    from urllib.parse import quote

    return (
        f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}"
        f"&issuer={quote(issuer)}&algorithm=SHA1&digits={TOTP_DIGITS}&period={TOTP_STEP}"
    )


# ------------------------------------------------------------------ secret box
@dataclass(frozen=True)
class SecretKey:
    key_id: str
    material: bytes


def parse_keys(raw: str) -> list[SecretKey]:
    """``"k2:<base64 32 bytes>,k1:<...>"``; the first key encrypts, all decrypt."""
    keys: list[SecretKey] = []
    for part in filter(None, (p.strip() for p in raw.split(","))):
        kid, _, b64 = part.partition(":")
        if not kid or not b64 or not kid.replace("-", "").replace("_", "").isalnum():
            raise CryptoError("each key must be <key-id>:<base64 of 32 bytes>")
        try:
            material = base64.b64decode(b64, validate=True)
        except ValueError as exc:
            raise CryptoError(f"key {kid} is not base64") from exc
        if len(material) != 32:
            raise CryptoError(f"key {kid} must be 32 bytes (AES-256)")
        if any(k.key_id == kid for k in keys):
            raise CryptoError(f"key id {kid} is repeated")
        keys.append(SecretKey(kid, material))
    return keys


class SecretBox:
    """AES-256-GCM with a key id in each ciphertext, so keys can rotate."""

    def __init__(self, keys: list[SecretKey]) -> None:
        if not keys:
            raise CryptoError("no encryption key is configured")
        self.keys = {k.key_id: k for k in keys}
        self.active = keys[0].key_id

    def encrypt(self, plaintext: bytes, aad: bytes = b"") -> str:
        nonce = secrets.token_bytes(12)
        ct = AESGCM(self.keys[self.active].material).encrypt(nonce, plaintext, aad)
        return f"v1:{self.active}:{base64.b64encode(nonce + ct).decode()}"

    def decrypt(self, blob: str, aad: bytes = b"") -> bytes:
        try:
            version, kid, b64 = blob.split(":", 2)
        except ValueError as exc:
            raise CryptoError("ciphertext format is not recognised") from exc
        if version != "v1" or kid not in self.keys:
            raise CryptoError(f"no key {kid!r} to decrypt this value")
        raw = base64.b64decode(b64)
        try:
            return AESGCM(self.keys[kid].material).decrypt(raw[:12], raw[12:], aad)
        except InvalidTag as exc:
            raise CryptoError("ciphertext failed authentication") from exc

    def key_id(self, blob: str) -> str:
        return blob.split(":", 2)[1]

    def rewrap(self, blob: str, aad: bytes = b"") -> str:
        """Re-encrypt under the active key (rotation)."""
        return self.encrypt(self.decrypt(blob, aad), aad)
