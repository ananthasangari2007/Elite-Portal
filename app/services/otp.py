"""Rotating assessment OTPs (authenticator style).

The DB keeps only a random seed per assessment and kind; the 6-digit code is
derived from the seed and the current 10-second step, so it is never stored
and a code read out now is useless a few seconds later.
"""
import hashlib
import hmac
import time

from config import Config

STEP_SECONDS = 10


def code_for(seed: str, assessment_id: int, kind: str, now: float | None = None) -> str:
    step = int((time.time() if now is None else now) // STEP_SECONDS)
    # Keyed with the server secret so a leaked code cannot be used to brute-force the short seed.
    msg = f"{assessment_id}:{kind}:{seed}:{step}".encode()
    digest = hmac.new(Config.SECRET_KEY.encode(), msg, hashlib.sha256).digest()
    return f"{int.from_bytes(digest[:4], 'big') % 10**6:06d}"


def seconds_left(now: float | None = None) -> int:
    return STEP_SECONDS - int((time.time() if now is None else now) % STEP_SECONDS)
