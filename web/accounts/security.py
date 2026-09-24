"""Second factor (RFC 6238 TOTP), field encryption, lockout, rate limiting.

TOTP is written out here rather than taken from a package: it is thirty lines
of standard-library HMAC, it is tested against the RFC's own vectors
(web/tests/test_accounts.py), and it is one dependency fewer to vet. Any
authenticator app that follows RFC 6238 (Google Authenticator, Microsoft
Authenticator, FreeOTP, Aegis) works with it.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import struct
import time
from datetime import timedelta
from urllib.parse import quote

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone

TOTP_STEP_S = 30
TOTP_DIGITS = 6
ISSUER = "ColdProof SA"


# --- TOTP -----------------------------------------------------------------------
def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")


def _key(secret_b32: str) -> bytes:
    padded = secret_b32.upper() + "=" * (-len(secret_b32) % 8)
    return base64.b32decode(padded)


def hotp(key: bytes, counter: int, digits: int = TOTP_DIGITS,
         digest=hashlib.sha1) -> str:
    mac = hmac.new(key, struct.pack(">Q", counter), digest).digest()
    offset = mac[-1] & 0x0F
    code = (struct.unpack(">I", mac[offset:offset + 4])[0] & 0x7FFFFFFF) % (10 ** digits)
    return str(code).zfill(digits)


def current_step(now: float | None = None) -> int:
    return int((time.time() if now is None else now) // TOTP_STEP_S)


def verify_totp(secret_b32: str, code: str, last_step: int,
                now: float | None = None, window: int = 1) -> int | None:
    """The accepted time step, or None. Refuses any step at or before
    `last_step`, so a code seen over someone's shoulder cannot be replayed."""
    code = (code or "").strip().replace(" ", "")
    if len(code) != TOTP_DIGITS or not code.isdigit():
        return None
    key = _key(secret_b32)
    step = current_step(now)
    for candidate in range(step - window, step + window + 1):
        if candidate <= last_step:
            continue
        if hmac.compare_digest(hotp(key, candidate), code):
            return candidate
    return None


def provisioning_uri(secret_b32: str, username: str) -> str:
    label = quote(f"{ISSUER}:{username}")
    return (f"otpauth://totp/{label}?secret={secret_b32}&issuer={quote(ISSUER)}"
            f"&digits={TOTP_DIGITS}&period={TOTP_STEP_S}")


def qr_svg(uri: str) -> str | None:
    """Inline SVG QR code, or None when segno is not installed (the secret is
    always shown as text as well, so enrolment never depends on it)."""
    try:
        import segno
    except ImportError:  # pragma: no cover - optional
        return None
    return segno.make(uri, error="m").svg_inline(scale=5, dark="#000000", light="#ffffff")


# --- field encryption -------------------------------------------------------------
def _fernet() -> Fernet:
    return Fernet(settings.COLDPROOF_FIELD_KEY.encode("ascii"))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode("utf-8")).decode("ascii")


def decrypt(token: str) -> str | None:
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError):
        return None


# --- lockout ------------------------------------------------------------------------
def accept_totp_step(profile, step: int) -> bool:
    """Record `step` as used, once. A conditional update, so two requests
    carrying the same code at the same moment cannot both succeed."""
    updated = type(profile).objects.filter(pk=profile.pk, totp_last_step__lt=step
                                           ).update(totp_last_step=step)
    if updated:
        profile.totp_last_step = step
    return updated == 1


def register_failure(profile) -> bool:
    """Count a failed attempt; returns True when this one locked the account."""
    profile.failed_attempts += 1
    locked_now = False
    if profile.failed_attempts >= settings.COLDPROOF_LOCKOUT_THRESHOLD:
        profile.locked_until = timezone.now() + timedelta(
            minutes=settings.COLDPROOF_LOCKOUT_MINUTES)
        profile.failed_attempts = 0
        locked_now = True
    profile.save(update_fields=["failed_attempts", "locked_until"])
    return locked_now


def clear_failures(profile) -> None:
    if profile.failed_attempts or profile.locked_until:
        profile.failed_attempts = 0
        profile.locked_until = None
        profile.save(update_fields=["failed_attempts", "locked_until"])


# --- per-address rate limit ------------------------------------------------------------
def rate_limited(ip: str | None, bucket: str = "login") -> bool:
    """True once an address has made too many attempts in the window. Counts
    every attempt, successful or not, so it also slows password spraying across
    many accounts, which a per-account lockout cannot see."""
    key = f"rl:{bucket}:{ip or 'unknown'}"
    window = settings.COLDPROOF_LOGIN_RATE_WINDOW_S
    cache.add(key, 0, timeout=window)
    try:
        count = cache.incr(key)
    except ValueError:  # expired between add and incr
        cache.set(key, 1, timeout=window)
        count = 1
    return count > settings.COLDPROOF_LOGIN_RATE


def pseudonymise_staff_number(staff_number: str) -> str:
    from coldproof_sa.lib.custody_record import pseudonymise
    return pseudonymise(staff_number.strip(), settings.COLDPROOF_SALT) if staff_number else ""


def generate_temporary_password() -> str:
    """Twenty characters from an unambiguous alphabet; shown once, must be changed."""
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(20))
