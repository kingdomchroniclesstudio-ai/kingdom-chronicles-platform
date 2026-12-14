from __future__ import annotations

import json
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def normalize_push_subscription(payload: Any) -> dict[str, str]:
    """Validate and return only the browser push fields that the server needs."""
    if not isinstance(payload, dict):
        raise ValueError("Push subscription must be a JSON object.")
    endpoint = str(payload.get("endpoint") or "").strip()
    keys = payload.get("keys")
    if not endpoint or len(endpoint) > 2048:
        raise ValueError("A valid push endpoint is required.")
    parsed = urlsplit(endpoint)
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("Push endpoints must be secure HTTPS URLs.")
    if not isinstance(keys, dict):
        raise ValueError("Push subscription keys are missing.")
    p256dh = str(keys.get("p256dh") or "").strip()
    auth = str(keys.get("auth") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{40,256}", p256dh):
        raise ValueError("The push p256dh key is invalid.")
    if not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", auth):
        raise ValueError("The push auth key is invalid.")
    return {"endpoint": endpoint, "p256dh": p256dh, "auth": auth}


def send_resend_email(
    *,
    api_key: str,
    from_address: str,
    recipient: str,
    subject: str,
    message: str,
    idempotency_key: str,
) -> str:
    """Send a plain-text owner alert through Resend's HTTPS API."""
    if not all((api_key.strip(), from_address.strip(), recipient.strip())):
        raise RuntimeError("Resend email settings are incomplete.")
    body = json.dumps({
        "from": from_address,
        "to": [recipient],
        "subject": subject[:180],
        "text": message[:12000],
    }).encode("utf-8")
    request = Request(
        "https://api.resend.com/emails",
        data=body,
        headers={
            "Authorization": f"Bearer {api_key.strip()}",
            "Content-Type": "application/json",
            "Idempotency-Key": idempotency_key,
        },
        method="POST",
    )
    try:
        with urlopen(request, timeout=10) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        # Do not persist provider response bodies; they may contain sensitive data.
        raise RuntimeError(f"Resend rejected the alert (HTTP {exc.code}).") from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("Resend could not be reached.") from exc
    if not isinstance(result, dict) or not result.get("id"):
        raise RuntimeError("Resend returned no email identifier.")
    return str(result["id"])


def send_web_push(
    *,
    subscription: dict[str, str],
    payload: dict[str, str],
    vapid_private_key: str,
    vapid_subject: str,
) -> int:
    """Send one encrypted Web Push notification using VAPID."""
    if not vapid_private_key.strip() or not vapid_subject.strip():
        raise RuntimeError("VAPID settings are incomplete.")
    try:
        from pywebpush import webpush
    except ImportError as exc:
        raise RuntimeError("The pywebpush package is not installed.") from exc
    response = webpush(
        subscription_info={
            "endpoint": subscription["endpoint"],
            "keys": {
                "p256dh": subscription["p256dh"],
                "auth": subscription["auth"],
            },
        },
        data=json.dumps(payload),
        vapid_private_key=vapid_private_key.strip(),
        vapid_claims={"sub": vapid_subject.strip()},
        ttl=60,
        timeout=10,
    )
    return int(getattr(response, "status_code", 201) or 201)
