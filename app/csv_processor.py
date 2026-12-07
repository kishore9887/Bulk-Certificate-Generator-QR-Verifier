"""CSV parsing, validation, deduplication, and bulk certificate generation."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.config import Settings
from app.db import Database
from app.pdf_gen import generate_certificate_pdf
from app.qr import encode_qr
from app.security import (
    compute_verification_hash,
    generate_certificate_id,
    short_signature,
)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "name": ("name", "student_name", "full_name", "recipient_name", "participant_name"),
    "email": ("email", "student_email", "recipient_email", "mail", "email_address"),
    "role": ("role", "achievement", "award", "position", "category"),
    "department": ("department", "dept", "branch", "stream", "organization"),
}


@dataclass(frozen=True)
class ValidRecipient:
    row_number: int
    name: str
    email: str
    role: str
    department: str


@dataclass(frozen=True)
class RowIssue:
    row_number: int
    kind: str  # "skipped" | "error"
    name: str
    email: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_number": self.row_number,
            "kind": self.kind,
            "name": self.name,
            "email": self.email,
            "reason": self.reason,
        }


def decode_csv_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _resolve_columns(fieldnames: list[str] | None) -> dict[str, str]:
    if not fieldnames:
        raise ValueError("CSV file is empty or missing a header row.")
    normalized = {col.strip().lower(): col for col in fieldnames if col and col.strip()}
    resolved: dict[str, str] = {}
    for canonical, aliases in HEADER_ALIASES.items():
        for alias in aliases:
            if alias in normalized:
                resolved[canonical] = normalized[alias]
                break
    if "name" not in resolved or "email" not in resolved:
        raise ValueError(
            "CSV must include 'name' and 'email' columns (optional: 'role', 'department')."
        )
    return resolved


def parse_and_validate_csv(
    csv_text: str,
    db: Database | None = None,
    event_id: int | None = None,
) -> tuple[list[ValidRecipient], list[RowIssue], int]:
    """Parse CSV text and classify rows into valid recipients, duplicates/skips, and errors."""
    reader = csv.DictReader(io.StringIO(csv_text))
    col_map = _resolve_columns(reader.fieldnames)

    valid: list[ValidRecipient] = []
    issues: list[RowIssue] = []
    seen_emails: set[str] = set()
    total_rows = 0

    for row_idx, row in enumerate(reader, start=2):
        # Skip completely blank lines
        if not any((v or "").strip() for v in row.values()):
            continue
        total_rows += 1

        name = (row.get(col_map["name"]) or "").strip()
        email = (row.get(col_map["email"]) or "").strip().lower()
        role = (row.get(col_map["role"]) or "").strip() if "role" in col_map else ""
        department = (
            (row.get(col_map["department"]) or "").strip()
            if "department" in col_map
            else ""
        )

        if len(name) < 2:
            issues.append(
                RowIssue(row_idx, "error", name, email, "Missing or invalid recipient name")
            )
            continue

        if not EMAIL_REGEX.match(email):
            issues.append(
                RowIssue(row_idx, "error", name, email, "Invalid email address format")
            )
            continue

        if email in seen_emails:
            issues.append(
                RowIssue(row_idx, "skipped", name, email, "Duplicate email in uploaded CSV")
            )
            continue

        if db is not None and event_id is not None and db.certificate_exists_for_event(event_id, email):
            issues.append(
                RowIssue(
                    row_idx,
                    "skipped",
                    name,
                    email,
                    "Certificate already issued for this email in the selected event",
                )
            )
            continue

        seen_emails.add(email)
        valid.append(
            ValidRecipient(
                row_number=row_idx,
                name=name,
                email=email,
                role=role or "Participant",
                department=department,
            )
        )

    return valid, issues, total_rows


def process_bulk_csv(
    *,
    csv_text: str,
    filename: str,
    event_id: int,
    db: Database,
    settings: Settings,
) -> dict[str, Any]:
    """Validate CSV, generate unique QR-embedded PDF certificates, and persist batch."""
    event = db.get_event(event_id)
    if event is None:
        raise ValueError(f"Event {event_id} not found.")

    valid_rows, issues, total_rows = parse_and_validate_csv(csv_text, db=db, event_id=event_id)
    skipped_count = sum(1 for item in issues if item.kind == "skipped")
    error_count = sum(1 for item in issues if item.kind == "error")

    batch = db.create_batch(
        event_id=event_id,
        filename=filename or "upload.csv",
        total_rows=total_rows,
        created_count=0,
        skipped_count=skipped_count,
        error_count=error_count,
    )

    created_certs: list[dict[str, Any]] = []
    for recipient in valid_rows:
        cert_id = generate_certificate_id()
        while db.get_certificate_by_code(cert_id) is not None:
            cert_id = generate_certificate_id()

        v_hash = compute_verification_hash(
            secret_key=settings.secret_key,
            certificate_id=cert_id,
            event_id=event_id,
            recipient_name=recipient.name,
            recipient_email=recipient.email,
        )
        sig = short_signature(v_hash)
        verify_url = f"{settings.public_base_url}/verify/{cert_id}?sig={sig}"
        qr = encode_qr(verify_url)

        pdf_filename = f"{cert_id}.pdf"
        pdf_path: Path = settings.certs_dir / pdf_filename
        generate_certificate_pdf(
            pdf_path,
            certificate_id=cert_id,
            recipient_name=recipient.name,
            role=recipient.role,
            department=recipient.department,
            event_title=event["title"],
            organizer_name=event["organizer_name"],
            issue_date=event["issue_date"],
            verify_url=verify_url,
            qr_code=qr,
            theme_name=event.get("theme", "classic-gold"),
        )

        record = db.insert_certificate(
            certificate_id=cert_id,
            event_id=event_id,
            batch_id=batch["id"],
            recipient_name=recipient.name,
            recipient_email=recipient.email,
            role=recipient.role,
            department=recipient.department,
            verification_hash=v_hash,
            pdf_filename=pdf_filename,
        )
        created_certs.append(
            {
                **record,
                "verify_url": verify_url,
                "pdf_url": f"/api/certificates/{cert_id}/pdf",
                "qr_url": f"/api/certificates/{cert_id}/qr",
            }
        )

    updated_batch = db.update_batch_counts(
        batch_id=batch["id"],
        created_count=len(created_certs),
        skipped_count=skipped_count,
        error_count=error_count,
    )

    return {
        "batch": updated_batch,
        "event": event,
        "created": created_certs,
        "issues": [i.to_dict() for i in issues],
        "zip_url": f"/api/batches/{batch['id']}/download",
    }
