"""HTTP REST API and static frontend server for Bulk Certificate Generator & QR Verifier."""

from __future__ import annotations

import io
import json
import mimetypes
import re
import zipfile
from email.parser import BytesParser
from email.policy import default as email_default_policy
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

from app.config import Settings, get_settings
from app.csv_processor import decode_csv_bytes, parse_and_validate_csv, process_bulk_csv
from app.db import Database
from app.qr import encode_qr
from app.security import short_signature, verify_certificate_integrity


def _parse_multipart_form(content_type: str, body: bytes) -> tuple[dict[str, str], dict[str, tuple[str, bytes]]]:
    """Parse multipart/form-data using Python's built-in email parser."""
    raw_message = (
        f"Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n".encode("latin-1") + body
    )
    msg = BytesParser(policy=email_default_policy).parsebytes(raw_message)
    fields: dict[str, str] = {}
    files: dict[str, tuple[str, bytes]] = {}
    if not msg.is_multipart():
        return fields, files
    for part in msg.iter_parts():
        name = part.get_param("name", header="content-disposition")
        if not name:
            continue
        filename = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if filename is not None:
            files[name] = (filename, payload)
        else:
            fields[name] = payload.decode("utf-8", errors="replace")
    return fields, files


def create_handler(db: Database, settings: Settings):
    """Build a request handler bound to the given Database and Settings."""

    class CertificateHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format: str, *args: Any) -> None:
            # Keep server output concise
            pass

        def _send_bytes(
            self,
            status: int,
            data: bytes,
            content_type: str,
            extra_headers: dict[str, str] | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _send_json(self, status: int, payload: Any) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, body, "application/json; charset=utf-8")

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length", "0") or "0")
            if length <= 0:
                return b""
            if length > 25 * 1024 * 1024:
                raise ValueError("Request payload exceeds 25MB limit.")
            return self.rfile.read(length)

        def _read_json(self) -> dict[str, Any]:
            raw = self._read_body()
            if not raw:
                return {}
            return json.loads(raw.decode("utf-8"))

        def _serve_file(self, file_path: Path, download_name: str | None = None) -> None:
            if not file_path.exists() or not file_path.is_file():
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "File not found."})
                return
            mime, _ = mimetypes.guess_type(str(file_path))
            headers: dict[str, str] = {}
            if download_name:
                headers["Content-Disposition"] = f'attachment; filename="{download_name}"'
            self._send_bytes(
                HTTPStatus.OK,
                file_path.read_bytes(),
                mime or "application/octet-stream",
                extra_headers=headers,
            )

        def _extract_csv_and_fields(self) -> tuple[str, str, dict[str, str]]:
            content_type = self.headers.get("Content-Type", "")
            raw_body = self._read_body()
            if content_type.startswith("multipart/form-data"):
                fields, files = _parse_multipart_form(content_type, raw_body)
                if "file" not in files:
                    raise ValueError("Missing CSV file in 'file' form field.")
                filename, file_bytes = files["file"]
                return decode_csv_bytes(file_bytes), filename, fields
            data = json.loads(raw_body.decode("utf-8")) if raw_body else {}
            csv_text = data.get("csv_text", "")
            if not csv_text:
                raise ValueError("Missing 'csv_text' in JSON payload.")
            filename = data.get("filename", "upload.csv")
            fields = {k: str(v) for k, v in data.items() if k not in ("csv_text", "filename")}
            return csv_text, filename, fields

        def _build_verify_response(self, cert_id: str, provided_sig: str | None) -> tuple[int, dict[str, Any]]:
            record = db.get_certificate_by_code(cert_id)
            if record is None:
                return HTTPStatus.NOT_FOUND, {
                    "verified": False,
                    "status": "NOT_FOUND",
                    "certificate_id": cert_id,
                    "message": "Fake or unknown certificate ID. No matching record exists.",
                }

            record_hmac_ok, sig_match = verify_certificate_integrity(
                settings.secret_key, record, provided_sig
            )
            short_sig = short_signature(record["verification_hash"])
            public_cert = {
                "certificate_id": record["certificate_id"],
                "recipient_name": record["recipient_name"],
                "recipient_email": record["recipient_email"],
                "role": record["role"],
                "department": record["department"],
                "event_id": record["event_id"],
                "event_title": record["event_title"],
                "organizer_name": record["organizer_name"],
                "issue_date": record["issue_date"],
                "theme": record["theme"],
                "issued_at": record["issued_at"],
                "status": record["status"],
                "revoke_reason": record["revoke_reason"],
                "revoked_at": record["revoked_at"],
                "pdf_url": f"/api/certificates/{record['certificate_id']}/pdf",
                "qr_url": f"/api/certificates/{record['certificate_id']}/qr",
                "verify_url": f"{settings.public_base_url}/verify/{record['certificate_id']}?sig={short_sig}",
            }

            if not record_hmac_ok or (sig_match is False):
                return HTTPStatus.OK, {
                    "verified": False,
                    "status": "TAMPERED",
                    "hmac_valid": record_hmac_ok,
                    "signature_match": sig_match,
                    "message": "Verification signature mismatch. QR link or record may be forged.",
                    "certificate": public_cert,
                }

            if record["status"] == "REVOKED":
                return HTTPStatus.OK, {
                    "verified": False,
                    "status": "REVOKED",
                    "hmac_valid": True,
                    "signature_match": sig_match,
                    "message": "This certificate was revoked by the organizer.",
                    "certificate": public_cert,
                }

            return HTTPStatus.OK, {
                "verified": True,
                "status": "VALID",
                "hmac_valid": True,
                "signature_match": sig_match,
                "message": "Original certificate verified against issuer registry.",
                "certificate": public_cert,
            }

        def do_OPTIONS(self) -> None:
            self._send_bytes(HTTPStatus.NO_CONTENT, b"", "text/plain")

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            qs = parse_qs(parsed.query)

            if path == "/api/health":
                self._send_json(HTTPStatus.OK, {"status": "ok", "stats": db.get_stats()})
                return

            if path == "/api/events":
                self._send_json(HTTPStatus.OK, {"events": db.list_events()})
                return

            if path == "/api/batches":
                self._send_json(HTTPStatus.OK, {"batches": db.list_batches()})
                return

            if path == "/api/sample-csv":
                self._serve_file(
                    settings.base_dir / "sample_data" / "sample_students.csv",
                    download_name="sample_students.csv",
                )
                return

            m_batch_zip = re.fullmatch(r"/api/batches/(\d+)/download", path)
            if m_batch_zip:
                batch_id = int(m_batch_zip.group(1))
                batch = db.get_batch(batch_id)
                if batch is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Batch not found."})
                    return
                certs = db.list_certificates(batch_id=batch_id, limit=5000)
                buf = io.BytesIO()
                with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for c in certs:
                        pdf_path = settings.certs_dir / c["pdf_filename"]
                        if pdf_path.exists():
                            safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", c["recipient_name"])
                            zf.write(pdf_path, arcname=f"{c['certificate_id']}_{safe_name}.pdf")
                zip_bytes = buf.getvalue()
                self._send_bytes(
                    HTTPStatus.OK,
                    zip_bytes,
                    "application/zip",
                    extra_headers={
                        "Content-Disposition": f'attachment; filename="batch_{batch_id}_certificates.zip"'
                    },
                )
                return

            if path == "/api/certificates":
                event_id = int(qs["event_id"][0]) if "event_id" in qs and qs["event_id"][0].isdigit() else None
                batch_id = int(qs["batch_id"][0]) if "batch_id" in qs and qs["batch_id"][0].isdigit() else None
                query = qs.get("q", [None])[0]
                status = qs.get("status", [None])[0]
                certs = db.list_certificates(event_id=event_id, batch_id=batch_id, query=query, status=status)
                for c in certs:
                    sig = short_signature(c["verification_hash"])
                    c["verify_url"] = f"{settings.public_base_url}/verify/{c['certificate_id']}?sig={sig}"
                    c["pdf_url"] = f"/api/certificates/{c['certificate_id']}/pdf"
                    c["qr_url"] = f"/api/certificates/{c['certificate_id']}/qr"
                self._send_json(HTTPStatus.OK, {"certificates": certs})
                return

            m_pdf = re.fullmatch(r"/api/certificates/([^/]+)/pdf", path)
            if m_pdf:
                cert_id = m_pdf.group(1)
                cert = db.get_certificate_by_code(cert_id)
                if cert is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Certificate not found."})
                    return
                self._serve_file(
                    settings.certs_dir / cert["pdf_filename"],
                    download_name=f"{cert['certificate_id']}.pdf",
                )
                return

            m_qr = re.fullmatch(r"/api/certificates/([^/]+)/qr", path)
            if m_qr:
                cert_id = m_qr.group(1)
                cert = db.get_certificate_by_code(cert_id)
                if cert is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Certificate not found."})
                    return
                sig = short_signature(cert["verification_hash"])
                verify_url = f"{settings.public_base_url}/verify/{cert['certificate_id']}?sig={sig}"
                svg = encode_qr(verify_url).to_svg()
                self._send_bytes(HTTPStatus.OK, svg.encode("utf-8"), "image/svg+xml; charset=utf-8")
                return

            m_verify = re.fullmatch(r"/api/verify/([^/]+)", path)
            if m_verify:
                cert_id = m_verify.group(1)
                provided_sig = qs.get("sig", [None])[0]
                status_code, payload = self._build_verify_response(cert_id, provided_sig)
                self._send_json(status_code, payload)
                return

            if path.startswith("/static/"):
                rel = path[len("/static/") :]
                target = (settings.static_dir / rel).resolve()
                if not str(target).startswith(str(settings.static_dir.resolve())):
                    self._send_json(HTTPStatus.FORBIDDEN, {"error": "Forbidden"})
                    return
                self._serve_file(target)
                return

            # SPA routes: /, /verify, /verify/<id>
            if path == "/" or path == "/verify" or path.startswith("/verify/"):
                self._serve_file(settings.static_dir / "index.html")
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Route not found."})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)

            try:
                if path == "/api/events":
                    data = self._read_json()
                    title = (data.get("title") or "").strip()
                    organizer = (data.get("organizer_name") or "").strip()
                    issue_date = (data.get("issue_date") or "").strip()
                    theme = (data.get("theme") or "classic-gold").strip()
                    if not title or not organizer or not issue_date:
                        self._send_json(
                            HTTPStatus.BAD_REQUEST,
                            {"error": "title, organizer_name, and issue_date are required."},
                        )
                        return
                    event = db.create_event(title, organizer, issue_date, theme)
                    self._send_json(HTTPStatus.CREATED, {"event": event})
                    return

                if path == "/api/certificates/preview-csv":
                    csv_text, filename, fields = self._extract_csv_and_fields()
                    event_id = int(fields["event_id"]) if fields.get("event_id", "").isdigit() else None
                    valid, issues, total_rows = parse_and_validate_csv(csv_text, db=db, event_id=event_id)
                    self._send_json(
                        HTTPStatus.OK,
                        {
                            "filename": filename,
                            "total_rows": total_rows,
                            "valid_count": len(valid),
                            "skipped_count": sum(1 for i in issues if i.kind == "skipped"),
                            "error_count": sum(1 for i in issues if i.kind == "error"),
                            "valid_rows": [
                                {
                                    "row_number": r.row_number,
                                    "name": r.name,
                                    "email": r.email,
                                    "role": r.role,
                                    "department": r.department,
                                }
                                for r in valid
                            ],
                            "issues": [i.to_dict() for i in issues],
                        },
                    )
                    return

                if path == "/api/certificates/bulk":
                    csv_text, filename, fields = self._extract_csv_and_fields()
                    raw_event_id = fields.get("event_id", "").strip()
                    if raw_event_id.isdigit():
                        event_id = int(raw_event_id)
                    else:
                        title = fields.get("event_title", "").strip()
                        organizer = fields.get("organizer_name", "").strip()
                        issue_date = fields.get("issue_date", "").strip()
                        theme = fields.get("theme", "classic-gold").strip() or "classic-gold"
                        if not title or not organizer or not issue_date:
                            self._send_json(
                                HTTPStatus.BAD_REQUEST,
                                {"error": "Provide either event_id or event_title, organizer_name, and issue_date."},
                            )
                            return
                        event = db.create_event(title, organizer, issue_date, theme)
                        event_id = int(event["id"])

                    result = process_bulk_csv(
                        csv_text=csv_text,
                        filename=filename,
                        event_id=event_id,
                        db=db,
                        settings=settings,
                    )
                    self._send_json(HTTPStatus.CREATED, result)
                    return

                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Route not found."})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except json.JSONDecodeError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Malformed JSON request body."})

        def do_PATCH(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            m_status = re.fullmatch(r"/api/certificates/([^/]+)/status", path)
            if not m_status:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Route not found."})
                return
            cert_id = m_status.group(1)
            try:
                data = self._read_json()
                status = (data.get("status") or "").strip().upper()
                reason = data.get("reason")
                updated = db.set_certificate_status(cert_id, status, reason)
                if updated is None:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Certificate not found."})
                    return
                self._send_json(HTTPStatus.OK, {"certificate": updated})
            except ValueError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except json.JSONDecodeError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Malformed JSON request body."})

    return CertificateHandler


def build_server(settings: Settings | None = None) -> tuple[ThreadingHTTPServer, Database, Settings]:
    cfg = settings or get_settings()
    db = Database(cfg.db_path)
    handler = create_handler(db, cfg)
    server = ThreadingHTTPServer((cfg.host, cfg.port), handler)
    return server, db, cfg
