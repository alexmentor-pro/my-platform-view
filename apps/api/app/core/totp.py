"""TOTP (RFC 6238) for staff two-factor sign-in; works with any authenticator app."""

import base64
import hashlib
import hmac
import secrets
import struct
import time
from urllib.parse import quote

STEP = 30
DIGITS = 6


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode().rstrip("=")


def _code(secret: str, counter: int) -> str:
    key = base64.b32decode(secret + "=" * (-len(secret) % 8))
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    off = digest[-1] & 0x0F
    num = struct.unpack(">I", digest[off : off + 4])[0] & 0x7FFFFFFF
    return str(num % 10**DIGITS).zfill(DIGITS)


def now_code(secret: str, at: float | None = None) -> str:
    return _code(secret, int((at or time.time()) // STEP))


def verify(secret: str | None, code: str | None, at: float | None = None) -> bool:
    """Accepts the current code and one step either side (clock drift)."""
    if not secret or not code:
        return False
    code = "".join(ch for ch in code if ch.isdigit())
    counter = int((at or time.time()) // STEP)
    return any(hmac.compare_digest(_code(secret, counter + d), code) for d in (-1, 0, 1))


def uri(secret: str, account: str, issuer: str = "AlexMentor") -> str:
    return f"otpauth://totp/{quote(issuer)}:{quote(account)}?secret={secret}&issuer={quote(issuer)}&digits={DIGITS}&period={STEP}"
