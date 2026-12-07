# CertVerify — Bulk Certificate Generator & QR Verifier

A complete, self-contained full-stack web application for event organizers to upload a student CSV, generate unique tamper-evident PDF certificates with embedded vector QR codes, export batches as `.zip`, and provide a public verification portal and `GET` API.

## Key Features
- **CSV Bulk Ingestion & Validation**: Supports `.csv` upload (drag-and-drop or multipart API) with pre-generation preview, email validation, and duplicate prevention (both intra-CSV and per-event).
- **Unique ID + Cryptographic Integrity**: Issues unique IDs (`CERT-YYYY-XXXXXXXX`) paired with an HMAC-SHA256 signature (`?sig=...`) embedded in each QR URL to detect forged links or tampered records.
- **Vector QR + A4 Landscape PDF Generation**: Generates standards-compliant QR codes (ISO/IEC 18004, ECC Level M) and crisp A4 landscape PDFs across 3 themes (`classic-gold`, `modern-indigo`, `academic-emerald`).
- **Batch ZIP Export & Registry Management**: Download all certificates in a batch as a `.zip`, search issued certificates, preview QR codes, and revoke/restore certificates with an audit reason.
- **Public Verification Portal & REST API**: Anyone scanning a QR code lands on `/verify/<certificate_id>?sig=...`, which queries `GET /api/verify/<certificate_id>` and displays `VALID`, `REVOKED`, `TAMPERED`, or `NOT_FOUND`.

## Project Structure
```text
bulk-certificate-verifier/
  app/
    config.py           # Runtime settings & persistent HMAC secret key
    db.py               # SQLite schema & queries (events, batches, certificates)
    security.py         # Certificate ID generator & HMAC-SHA256 verification
    qr.py               # Pure-Python ISO/IEC 18004 QR encoder (Versions 1-10, ECC-M)
    pdf_gen.py          # Pure-Python A4 landscape PDF generator with vector QR
    csv_processor.py    # CSV validation, deduplication & bulk orchestration
    server.py           # Threaded HTTP REST API + SPA static server
  static/
    index.html          # Organizer Studio, Registry, Public Verifier & API Explorer
    styles.css          # Responsive UI styling
    app.js              # Frontend state & API interactions
  sample_data/
    sample_students.csv # Ready-to-test college event CSV
  docs/
    mysql_schema.sql    # Equivalent MySQL 8+ DDL for production scaling
  tests/
    test_suite.py       # Unit + E2E HTTP integration tests
  run.py                # Application entry point
```

## Quick Start (Python 3.10+)
No external package installation is required—the app runs directly on Python's standard library.

```bash
python run.py --host 127.0.0.1 --port 8000
```

Then open `http://127.0.0.1:8000` in your browser:
1. Click **Load Sample CSV** in **Organizer Studio**.
2. Click **Validate & Preview Rows**, then **Generate Certificates + QR PDFs**.
3. Download individual PDFs, download the full **ZIP**, or click **Verify** / scan the QR code to test the **Public Verifier**.

> **Tip for mobile QR scanning on local Wi-Fi:** Start the server with your LAN IP so phone cameras on the same network can open the QR link:
> `python run.py --host 0.0.0.0 --port 8000 --public-url http://<YOUR-LAN-IP>:8000`

## Running Tests
```bash
python -m unittest discover -s tests -v
```

## Public Verification API
`GET /api/verify/<certificate_id>?sig=<12-char-hmac-prefix>`

Example responses:
- **200 OK (`VALID`)**: `{ "verified": true, "status": "VALID", "hmac_valid": true, "signature_match": true, "certificate": { ... } }`
- **200 OK (`REVOKED`)**: `{ "verified": false, "status": "REVOKED", ... }`
- **200 OK (`TAMPERED`)**: `{ "verified": false, "status": "TAMPERED", "signature_match": false, ... }`
- **404 Not Found (`NOT_FOUND`)**: `{ "verified": false, "status": "NOT_FOUND", ... }`
