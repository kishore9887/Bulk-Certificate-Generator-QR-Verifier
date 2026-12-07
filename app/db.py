"""SQLite persistence layer for events, batches, and certificates."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator


SCHEMA_SQL = """
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    organizer_name TEXT NOT NULL,
    issue_date TEXT NOT NULL,
    theme TEXT NOT NULL DEFAULT 'classic-gold',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id INTEGER NOT NULL,
    filename TEXT NOT NULL,
    total_rows INTEGER NOT NULL DEFAULT 0,
    created_count INTEGER NOT NULL DEFAULT 0,
    skipped_count INTEGER NOT NULL DEFAULT 0,
    error_count INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS certificates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    certificate_id TEXT NOT NULL UNIQUE,
    event_id INTEGER NOT NULL,
    batch_id INTEGER NOT NULL,
    recipient_name TEXT NOT NULL,
    recipient_email TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'Participant',
    department TEXT NOT NULL DEFAULT '',
    verification_hash TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'VALID' CHECK (status IN ('VALID', 'REVOKED')),
    revoke_reason TEXT,
    revoked_at TEXT,
    pdf_filename TEXT NOT NULL,
    issued_at TEXT NOT NULL,
    FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
    FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE CASCADE,
    UNIQUE (event_id, recipient_email)
);

CREATE INDEX IF NOT EXISTS idx_certificates_code ON certificates(certificate_id);
CREATE INDEX IF NOT EXISTS idx_certificates_event ON certificates(event_id);
CREATE INDEX IF NOT EXISTS idx_certificates_batch ON certificates(batch_id);
"""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    """Thin SQLite wrapper for certificate issuance and verification."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_db()

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def init_db(self) -> None:
        with self.connect() as conn:
            conn.executescript(SCHEMA_SQL)

    def create_event(
        self,
        title: str,
        organizer_name: str,
        issue_date: str,
        theme: str = "classic-gold",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO events (title, organizer_name, issue_date, theme, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (title.strip(), organizer_name.strip(), issue_date.strip(), theme, now),
            )
            row = conn.execute("SELECT * FROM events WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def get_event(self, event_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute("SELECT * FROM events WHERE id = ?", (event_id,)).fetchone()
            return dict(row) if row else None

    def list_events(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT e.*,
                       COUNT(c.id) AS certificate_count
                FROM events e
                LEFT JOIN certificates c ON c.event_id = e.id
                GROUP BY e.id
                ORDER BY e.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def create_batch(
        self,
        event_id: int,
        filename: str,
        total_rows: int,
        created_count: int,
        skipped_count: int,
        error_count: int,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.connect() as conn:
            cur = conn.execute(
                """
                INSERT INTO batches (
                    event_id, filename, total_rows, created_count,
                    skipped_count, error_count, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, filename, total_rows, created_count, skipped_count, error_count, now),
            )
            row = conn.execute("SELECT * FROM batches WHERE id = ?", (cur.lastrowid,)).fetchone()
            return dict(row)

    def update_batch_counts(
        self,
        batch_id: int,
        created_count: int,
        skipped_count: int,
        error_count: int,
    ) -> dict[str, Any]:
        with self.connect() as conn:
            conn.execute(
                """
                UPDATE batches
                SET created_count = ?, skipped_count = ?, error_count = ?
                WHERE id = ?
                """,
                (created_count, skipped_count, error_count, batch_id),
            )
            row = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
            return dict(row)

    def get_batch(self, batch_id: int) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT b.*, e.title AS event_title, e.organizer_name, e.issue_date
                FROM batches b
                JOIN events e ON e.id = b.event_id
                WHERE b.id = ?
                """,
                (batch_id,),
            ).fetchone()
            return dict(row) if row else None

    def list_batches(self) -> list[dict[str, Any]]:
        with self.connect() as conn:
            rows = conn.execute(
                """
                SELECT b.*, e.title AS event_title, e.organizer_name, e.issue_date, e.theme
                FROM batches b
                JOIN events e ON e.id = b.event_id
                ORDER BY b.id DESC
                """
            ).fetchall()
            return [dict(r) for r in rows]

    def certificate_exists_for_event(self, event_id: int, recipient_email: str) -> bool:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT 1 FROM certificates
                WHERE event_id = ? AND LOWER(recipient_email) = LOWER(?)
                """,
                (event_id, recipient_email.strip()),
            ).fetchone()
            return row is not None

    def insert_certificate(
        self,
        certificate_id: str,
        event_id: int,
        batch_id: int,
        recipient_name: str,
        recipient_email: str,
        role: str,
        department: str,
        verification_hash: str,
        pdf_filename: str,
        issued_at: str | None = None,
    ) -> dict[str, Any]:
        ts = issued_at or utc_now_iso()
        with self.connect() as conn:
            conn.execute(
                """
                INSERT INTO certificates (
                    certificate_id, event_id, batch_id,
                    recipient_name, recipient_email, role, department,
                    verification_hash, status, pdf_filename, issued_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'VALID', ?, ?)
                """,
                (
                    certificate_id,
                    event_id,
                    batch_id,
                    recipient_name.strip(),
                    recipient_email.strip().lower(),
                    role.strip() or "Participant",
                    department.strip(),
                    verification_hash,
                    pdf_filename,
                    ts,
                ),
            )
            row = conn.execute(
                "SELECT * FROM certificates WHERE certificate_id = ?",
                (certificate_id,),
            ).fetchone()
            return dict(row)

    def get_certificate_by_code(self, certificate_id: str) -> dict[str, Any] | None:
        with self.connect() as conn:
            row = conn.execute(
                """
                SELECT c.*,
                       e.title AS event_title,
                       e.organizer_name,
                       e.issue_date,
                       e.theme
                FROM certificates c
                JOIN events e ON e.id = c.event_id
                WHERE UPPER(c.certificate_id) = UPPER(?)
                """,
                (certificate_id.strip(),),
            ).fetchone()
            return dict(row) if row else None

    def list_certificates(
        self,
        event_id: int | None = None,
        batch_id: int | None = None,
        query: str | None = None,
        status: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if event_id is not None:
            clauses.append("c.event_id = ?")
            params.append(event_id)
        if batch_id is not None:
            clauses.append("c.batch_id = ?")
            params.append(batch_id)
        if status in ("VALID", "REVOKED"):
            clauses.append("c.status = ?")
            params.append(status)
        if query and query.strip():
            like = f"%{query.strip()}%"
            clauses.append(
                "(c.certificate_id LIKE ? OR c.recipient_name LIKE ? OR c.recipient_email LIKE ? OR e.title LIKE ?)"
            )
            params.extend([like, like, like, like])

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT c.*, e.title AS event_title, e.organizer_name, e.issue_date, e.theme
            FROM certificates c
            JOIN events e ON e.id = c.event_id
            {where_sql}
            ORDER BY c.id DESC
            LIMIT ?
        """
        params.append(limit)
        with self.connect() as conn:
            rows = conn.execute(sql, params).fetchall()
            return [dict(r) for r in rows]

    def set_certificate_status(
        self,
        certificate_id: str,
        status: str,
        reason: str | None = None,
    ) -> dict[str, Any] | None:
        if status not in ("VALID", "REVOKED"):
            raise ValueError("status must be VALID or REVOKED")
        revoked_at = utc_now_iso() if status == "REVOKED" else None
        revoke_reason = (reason or "").strip() if status == "REVOKED" else None
        with self.connect() as conn:
            cur = conn.execute(
                """
                UPDATE certificates
                SET status = ?, revoke_reason = ?, revoked_at = ?
                WHERE UPPER(certificate_id) = UPPER(?)
                """,
                (status, revoke_reason, revoked_at, certificate_id.strip()),
            )
            if cur.rowcount == 0:
                return None
        return self.get_certificate_by_code(certificate_id)

    def get_stats(self) -> dict[str, int]:
        with self.connect() as conn:
            events_count = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            batches_count = conn.execute("SELECT COUNT(*) FROM batches").fetchone()[0]
            total_certs = conn.execute("SELECT COUNT(*) FROM certificates").fetchone()[0]
            valid_certs = conn.execute(
                "SELECT COUNT(*) FROM certificates WHERE status = 'VALID'"
            ).fetchone()[0]
            revoked_certs = conn.execute(
                "SELECT COUNT(*) FROM certificates WHERE status = 'REVOKED'"
            ).fetchone()[0]
            return {
                "events": events_count,
                "batches": batches_count,
                "certificates": total_certs,
                "valid_certificates": valid_certs,
                "revoked_certificates": revoked_certs,
            }
