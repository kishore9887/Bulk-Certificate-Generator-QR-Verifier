"""Unit and end-to-end HTTP integration tests for Bulk Certificate Generator & QR Verifier."""

from __future__ import annotations

import io
import json
import re
import tempfile
import unittest
import zipfile
from pathlib import Path

from app.config import get_settings
from app.csv_processor import parse_and_validate_csv
from app.db import Database
from app.pdf_gen import generate_certificate_pdf
from app.qr import encode_qr
from app.security import compute_verification_hash, short_signature, verify_certificate_integrity
from app.server import create_handler


class TestQRCodeEncoder(unittest.TestCase):
    def test_qr_patterns_and_versions(self) -> None:
        short_qr = encode_qr("http://127.0.0.1:8000/verify/CERT-2026-AABBCCDD?sig=1234567890AB")
        self.assertGreaterEqual(short_qr.version, 3)
        self.assertEqual(short_qr.size, short_qr.version * 4 + 17)

        # Check dark module at (size - 8, 8)
        self.assertTrue(short_qr.matrix[short_qr.size - 8][8])

        # Check top-left finder center 3x3 dark block
        for r in range(2, 5):
            for c in range(2, 5):
                self.assertTrue(short_qr.matrix[r][c])

        # Check timing patterns on row 6 and col 6
        for idx in range(8, short_qr.size - 8):
            expected = idx % 2 == 0
            self.assertEqual(short_qr.matrix[6][idx], expected)
            self.assertEqual(short_qr.matrix[idx][6], expected)

        # Ensure Version 7+ (version info blocks) works cleanly for long URLs
        long_url = "https://certificates.example-university.edu/verify/CERT-2026-AABBCCDD?" + ("x=1&" * 28)
        long_qr = encode_qr(long_url)
        self.assertGreaterEqual(long_qr.version, 7)

        svg = short_qr.to_svg()
        self.assertIn("<svg", svg)
        self.assertIn("</svg>", svg)


class TestPDFGenerator(unittest.TestCase):
    def test_pdf_structure_and_xref_offsets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "test_cert.pdf"
            qr = encode_qr("http://127.0.0.1:8000/verify/CERT-2026-12345678?sig=ABCDEF123456")
            generate_certificate_pdf(
                pdf_path,
                certificate_id="CERT-2026-12345678",
                recipient_name="Priya Nair",
                role="First Prize Winner",
                department="AI & Data Science",
                event_title="National HackFest 2026",
                organizer_name="VSB Engineering College",
                issue_date="2026-12-07",
                verify_url="http://127.0.0.1:8000/verify/CERT-2026-12345678?sig=ABCDEF123456",
                qr_code=qr,
                theme_name="modern-indigo",
            )
            raw = pdf_path.read_bytes()
            self.assertTrue(raw.startswith(b"%PDF-1.4"))
            self.assertTrue(raw.rstrip().endswith(b"%%EOF"))
            self.assertIn(b"Priya Nair", raw)
            self.assertIn(b"CERT-2026-12345678", raw)

            # Verify xref offsets actually point to each "N 0 obj"
            text = raw.decode("latin-1")
            xref_match = re.search(r"startxref\s+(\d+)\s+%%EOF", text)
            self.assertIsNotNone(xref_match)
            xref_pos = int(xref_match.group(1))
            self.assertTrue(raw[xref_pos:].startswith(b"xref"))
            for obj_num in range(1, 10):
                m = re.search(rf"(\d{{10}}) 00000 n", text[xref_pos:])
                self.assertIsNotNone(m)
            for match in re.finditer(r"(\d{10}) 00000 n", text[xref_pos:]):
                off = int(match.group(1))
                self.assertRegex(raw[off : off + 16].decode("latin-1"), r"^\d+ 0 obj")


class TestCSVAndSecurity(unittest.TestCase):
    def test_csv_validation_duplicates_and_errors(self) -> None:
        csv_text = (
            "name,email,role,department\n"
            "Aarav Sharma,aarav@college.edu,Winner,CSE\n"
            "Aarav Duplicate,aarav@college.edu,Participant,CSE\n"
            "Bad Email,not-an-email,Participant,ECE\n"
            ",missing@college.edu,Participant,IT\n"
        )
        valid, issues, total = parse_and_validate_csv(csv_text)
        self.assertEqual(total, 4)
        self.assertEqual(len(valid), 1)
        self.assertEqual(valid[0].name, "Aarav Sharma")
        self.assertEqual(sum(1 for i in issues if i.kind == "skipped"), 1)
        self.assertEqual(sum(1 for i in issues if i.kind == "error"), 2)

    def test_hmac_integrity_and_tamper_detection(self) -> None:
        secret = "unit-test-secret"
        h = compute_verification_hash(secret, "CERT-2026-11112222", 1, "Karthik Raja", "karthik@college.edu")
        record = {
            "certificate_id": "CERT-2026-11112222",
            "event_id": 1,
            "recipient_name": "Karthik Raja",
            "recipient_email": "karthik@college.edu",
            "verification_hash": h,
        }
        rec_ok, sig_ok = verify_certificate_integrity(secret, record, short_signature(h))
        self.assertTrue(rec_ok)
        self.assertTrue(sig_ok)

        rec_ok, bad_sig_ok = verify_certificate_integrity(secret, record, "DEADBEEF0000")
        self.assertTrue(rec_ok)
        self.assertFalse(bad_sig_ok)

        tampered = {**record, "recipient_name": "Someone Else"}
        tampered_ok, _ = verify_certificate_integrity(secret, tampered, None)
        self.assertFalse(tampered_ok)


class _DummyRequest:
    """In-memory socket-like wrapper to exercise BaseHTTPRequestHandler directly."""

    def __init__(self, raw_request: bytes) -> None:
        self._rfile = io.BytesIO(raw_request)
        self._wfile = io.BytesIO()

    def makefile(self, mode: str, *args, **kwargs):  # type: ignore[no-untyped-def]
        if "r" in mode:
            return self._rfile
        return self._wfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def close(self) -> None:
        pass


class _DummyServer:
    server_name = "127.0.0.1"
    server_port = 8000


class TestEndToEndHTTPServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.cfg = get_settings(
            data_dir=Path(self.tmp_dir.name),
            host="127.0.0.1",
            port=8000,
            public_base_url="http://127.0.0.1:8000",
        )
        self.db = Database(self.cfg.db_path)
        self.handler_cls = create_handler(self.db, self.cfg)

    def tearDown(self) -> None:
        self.tmp_dir.cleanup()

    def _request(
        self,
        method: str,
        path: str,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        hdrs = {"Host": "127.0.0.1:8000", "Connection": "close"}
        if headers:
            hdrs.update(headers)
        if body is not None:
            hdrs["Content-Length"] = str(len(body))
        head_lines = [f"{method} {path} HTTP/1.1"] + [f"{k}: {v}" for k, v in hdrs.items()]
        raw_req = ("\r\n".join(head_lines) + "\r\n\r\n").encode("latin-1") + (body or b"")
        dummy_req = _DummyRequest(raw_req)
        self.handler_cls(dummy_req, ("127.0.0.1", 50000), _DummyServer())

        raw_resp = dummy_req._wfile.getvalue()
        header_part, resp_body = raw_resp.split(b"\r\n\r\n", 1)
        lines = header_part.decode("latin-1").split("\r\n")
        status_code = int(lines[0].split()[1])
        resp_headers: dict[str, str] = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                resp_headers[k.strip()] = v.strip()
        return status_code, resp_headers, resp_body

    def test_full_bulk_flow_multipart_and_verification(self) -> None:
        # 1. Health check
        status, _, raw = self._request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["status"], "ok")

        # 2. Multipart CSV upload (creates event + batch + PDFs + QRs)
        boundary = "----CertVerifyBoundary123"
        csv_bytes = (
            b"name,email,role,department\n"
            b"Aarav Sharma,aarav@college.edu,Winner,CSE\n"
            b"Priya Nair,priya@college.edu,Finalist,AIDS\n"
            b"Invalid Row,bad-email,Participant,ECE\n"
        )
        parts = [
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"event_title\"\r\n\r\nAI Summit 2026\r\n",
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"organizer_name\"\r\n\r\nVSB College\r\n",
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"issue_date\"\r\n\r\n2026-12-07\r\n",
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"theme\"\r\n\r\nacademic-emerald\r\n",
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"students.csv\"\r\nContent-Type: text/csv\r\n\r\n",
        ]
        body = "".join(parts).encode("utf-8") + csv_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")
        status, _, raw = self._request(
            "POST",
            "/api/certificates/bulk",
            body=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        self.assertEqual(status, 201)
        result = json.loads(raw)
        self.assertEqual(result["batch"]["created_count"], 2)
        self.assertEqual(result["batch"]["error_count"], 1)
        self.assertEqual(len(result["created"]), 2)

        cert = result["created"][0]
        cert_id = cert["certificate_id"]
        sig = cert["verify_url"].split("sig=")[1]

        # 3. Verify valid certificate via public GET API
        status, _, raw = self._request("GET", f"/api/verify/{cert_id}?sig={sig}")
        self.assertEqual(status, 200)
        verify_data = json.loads(raw)
        self.assertTrue(verify_data["verified"])
        self.assertEqual(verify_data["status"], "VALID")
        self.assertTrue(verify_data["signature_match"])

        # 4. Verify tampered signature detection
        status, _, raw = self._request("GET", f"/api/verify/{cert_id}?sig=WRONG0000000")
        self.assertEqual(status, 200)
        tamper_data = json.loads(raw)
        self.assertFalse(tamper_data["verified"])
        self.assertEqual(tamper_data["status"], "TAMPERED")

        # 5. Verify unknown / fake ID returns 404 NOT_FOUND
        status, _, raw = self._request("GET", "/api/verify/CERT-2026-FAKE1234")
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["status"], "NOT_FOUND")

        # 6. Download individual PDF & SVG QR
        status, headers, pdf_bytes = self._request("GET", f"/api/certificates/{cert_id}/pdf")
        self.assertEqual(status, 200)
        self.assertIn("application/pdf", headers["Content-Type"])
        self.assertTrue(pdf_bytes.startswith(b"%PDF-1.4"))

        status, headers, svg_bytes = self._request("GET", f"/api/certificates/{cert_id}/qr")
        self.assertEqual(status, 200)
        self.assertIn("image/svg+xml", headers["Content-Type"])
        self.assertIn(b"<svg", svg_bytes)

        # 7. Download batch ZIP and verify it contains 2 PDFs
        status, headers, zip_bytes = self._request("GET", result["zip_url"])
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/zip")
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            names = zf.namelist()
            self.assertEqual(len(names), 2)
            for name in names:
                self.assertTrue(name.endswith(".pdf"))
                self.assertTrue(zf.read(name).startswith(b"%PDF-1.4"))

        # 8. Revoke certificate, confirm public verifier reports REVOKED, then restore
        status, _, raw = self._request(
            "PATCH",
            f"/api/certificates/{cert_id}/status",
            body=json.dumps({"status": "REVOKED", "reason": "Wrong spelling"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 200)

        status, _, raw = self._request("GET", f"/api/verify/{cert_id}?sig={sig}")
        self.assertEqual(status, 200)
        revoked_data = json.loads(raw)
        self.assertFalse(revoked_data["verified"])
        self.assertEqual(revoked_data["status"], "REVOKED")
        self.assertEqual(revoked_data["certificate"]["revoke_reason"], "Wrong spelling")

        # 9. Re-uploading same CSV against the same event skips duplicates
        event_id = result["event"]["id"]
        dup_payload = json.dumps(
            {
                "event_id": event_id,
                "filename": "reupload.csv",
                "csv_text": "name,email,role\nAarav Sharma,aarav@college.edu,Winner\nNew Student,new@college.edu,Participant\n",
            }
        ).encode("utf-8")
        status, _, raw = self._request(
            "POST",
            "/api/certificates/bulk",
            body=dup_payload,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 201)
        reupload = json.loads(raw)
        self.assertEqual(reupload["batch"]["created_count"], 1)
        self.assertEqual(reupload["batch"]["skipped_count"], 1)

        # 10. Public SPA route /verify/<id> serves HTML
        status, headers, html = self._request("GET", f"/verify/{cert_id}")
        self.assertEqual(status, 200)
        self.assertIn("text/html", headers["Content-Type"])
        self.assertIn(b"CertVerify", html)


if __name__ == "__main__":
    unittest.main()
