"""Argon2id password hashing (spec §6.3)."""
from __future__ import annotations
import asyncio, unicodedata
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

# m=64 MiB, t=3, p=1. Memory-hardness is also a DoS lever on a shared KVM
# guest, so all hashing passes through a semaphore that bounds peak use.
_hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=1,
                         hash_len=32, salt_len=16)
_sem = asyncio.Semaphore(4)          # peak Argon2 memory <= 256 MiB

MAX_BYTES = 256


def min_length() -> int:
    """Read at call time, not import time, so tests and deployments can vary it
    without the module caching a stale value."""
    try:
        from maihome_api.config import settings
        return int(settings().PORTAL_PASSWORD_MIN_LENGTH)
    except Exception:
        return 12


def normalise(password: str) -> str:
    """NFKC before hashing so the same typed password always matches. Never
    truncate or strip — NIST SP 800-63B is explicit that all characters,
    including spaces and emoji, must be accepted as given."""
    return unicodedata.normalize("NFKC", password)


def policy_errors(password: str, user_inputs: list[str] | None = None) -> list[str]:
    """NIST-aligned: length and blocklist, no composition rules, no rotation,
    no hints, no security questions."""
    p = normalise(password)
    errs = []
    floor = min_length()
    if len(p) < floor:
        errs.append(f"must be at least {floor} characters")
    if len(p.encode()) > MAX_BYTES:
        errs.append(f"must be at most {MAX_BYTES} bytes")
    low = p.lower()
    for bad in (user_inputs or []) + ["maihome", "woningcorporatie", "portal"]:
        if bad and len(bad) >= 4 and bad.lower() in low:
            errs.append("must not contain the site or account name")
            break
    return errs


async def hash_password(password: str) -> str:
    async with _sem:
        return await asyncio.to_thread(_hasher.hash, normalise(password))


async def verify(stored: str, password: str) -> tuple[bool, bool]:
    """Returns (ok, needs_rehash). Always runs the KDF so a missing account and
    a wrong password take the same time."""
    async with _sem:
        try:
            await asyncio.to_thread(_hasher.verify, stored, normalise(password))
        except (VerifyMismatchError, InvalidHashError, Exception):
            return (False, False)
        return (True, _hasher.check_needs_rehash(stored))


DUMMY_HASH = _hasher.hash("dummy-password-for-timing-equalisation")
