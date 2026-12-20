"""One-line key=value security events on the `security` logger.

Never pass passwords, tokens or full emails: emails are hashed, values are
stripped of newlines so a caller cannot forge extra log lines.
"""
import hashlib
import logging

logger = logging.getLogger("security")


def email_ref(email: str | None) -> str:
    # Short hash lets you spot one account being attacked without storing the address.
    return hashlib.sha256((email or "").strip().lower().encode()).hexdigest()[:10]


def _clean(value) -> str:
    return " ".join(str(value).split())[:200]


def security_event(event: str, request=None, **fields) -> None:
    if request is not None:
        client = getattr(request, "client", None)
        fields.setdefault("ip", client.host if client else "-")
        fields.setdefault("path", request.url.path)
    parts = [f"event={event}"] + [f"{k}={_clean(v)}" for k, v in fields.items() if v is not None]
    logger.warning(" ".join(parts))
