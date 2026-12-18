"""HMAC-SHA256 signed QR pass generation and constant-time verification."""

import base64
import hashlib
import hmac
import json
from typing import Any

TOKEN_PREFIX = "QPASS1"


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(raw: str) -> bytes:
    padding = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode((raw + padding).encode("ascii"))


def sign_qr_pass(
    *,
    registration_id: str,
    event_id: str,
    pass_code: str,
    nonce: str,
    secret: str,
) -> str:
    """Create a compact, tamper-evident HMAC-SHA256 signed QR token."""
    payload = {
        "rid": registration_id,
        "eid": event_id,
        "code": pass_code,
        "nonce": nonce,
    }
    encoded_payload = _b64url_encode(
        json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    )
    signature = hmac.new(
        secret.encode("utf-8"),
        f"{TOKEN_PREFIX}.{encoded_payload}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    encoded_sig = _b64url_encode(signature)
    return f"{TOKEN_PREFIX}.{encoded_payload}.{encoded_sig}"


def verify_qr_pass(token: str, *, secret: str) -> dict[str, Any]:
    """Verify an HMAC-SHA256 signed QR token and return its decoded claims."""
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != TOKEN_PREFIX:
        raise ValueError("Invalid QR pass token format.")

    _, encoded_payload, encoded_sig = parts
    expected_sig = hmac.new(
        secret.encode("utf-8"),
        f"{TOKEN_PREFIX}.{encoded_payload}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    expected_b64 = _b64url_encode(expected_sig)

    if not hmac.compare_digest(encoded_sig, expected_b64):
        raise ValueError("QR pass signature verification failed (forged or tampered pass).")

    try:
        decoded = json.loads(_b64url_decode(encoded_payload).decode("utf-8"))
    except Exception as exc:
        raise ValueError("Malformed QR pass payload.") from exc

    for key in ("rid", "eid", "code", "nonce"):
        if not isinstance(decoded.get(key), str) or not decoded[key].strip():
            raise ValueError(f"QR pass missing claim: {key}")

    return decoded


def is_signed_qr_token(value: str) -> bool:
    """Return True if the scanned string looks like a signed QR pass token."""
    return value.strip().startswith(f"{TOKEN_PREFIX}.")
