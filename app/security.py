"""Cryptographic ID generation and HMAC verification utilities."""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timezone


def generate_certificate_id(year: int | None = None) -> str:
    """Generate a unique human-readable certificate identifier."""
    yr = year or datetime.now(timezone.utc).year
    token = secrets.token_hex(4).upper()
    return f"CERT-{yr}-{token}"


def compute_verification_hash(
    secret_key: str,
    certificate_id: str,
    event_id: int,
    recipient_name: str,
    recipient_email: str,
) -> str:
    """Compute an HMAC-SHA256 signature binding certificate ID to recipient and event."""
    payload = "|".join(
        [
            certificate_id.strip().upper(),
            str(event_id),
            recipient_name.strip(),
            recipient_email.strip().lower(),
        ]
    ).encode("utf-8")
    return hmac.new(secret_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def short_signature(full_hash: str) -> str:
    """Return compact uppercase prefix for embedding into QR URLs."""
    return full_hash[:12].upper()


def verify_certificate_integrity(
    secret_key: str,
    cert_record: dict,
    provided_sig: str | None = None,
) -> tuple[bool, bool | None]:
    """
    Validate stored HMAC against certificate fields and optional QR signature.

    Returns:
        (record_hmac_valid, qr_sig_valid_or_none)
    """
    expected = compute_verification_hash(
        secret_key=secret_key,
        certificate_id=cert_record["certificate_id"],
        event_id=int(cert_record["event_id"]),
        recipient_name=cert_record["recipient_name"],
        recipient_email=cert_record["recipient_email"],
    )
    record_ok = hmac.compare_digest(expected.lower(), cert_record["verification_hash"].lower())

    if provided_sig is None or not provided_sig.strip():
        return record_ok, None

    expected_short = short_signature(expected)
    sig_ok = hmac.compare_digest(expected_short, provided_sig.strip().upper())
    return record_ok, sig_ok
