-- MySQL 8+ equivalent schema for production deployment
-- Mirrors the SQLite schema used in app/db.py

CREATE TABLE IF NOT EXISTS events (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    title VARCHAR(200) NOT NULL,
    organizer_name VARCHAR(200) NOT NULL,
    issue_date DATE NOT NULL,
    theme VARCHAR(40) NOT NULL DEFAULT 'classic-gold',
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS batches (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    event_id BIGINT UNSIGNED NOT NULL,
    filename VARCHAR(255) NOT NULL,
    total_rows INT NOT NULL,
    created_count INT NOT NULL,
    skipped_count INT NOT NULL,
    error_count INT NOT NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT fk_batches_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS certificates (
    id BIGINT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    certificate_id VARCHAR(64) NOT NULL UNIQUE,
    event_id BIGINT UNSIGNED NOT NULL,
    batch_id BIGINT UNSIGNED NOT NULL,
    recipient_name VARCHAR(200) NOT NULL,
    recipient_email VARCHAR(255) NOT NULL,
    role VARCHAR(120) NOT NULL DEFAULT 'Participant',
    verification_hash VARCHAR(64) NOT NULL,
    status ENUM('VALID', 'REVOKED') NOT NULL DEFAULT 'VALID',
    revoke_reason VARCHAR(255) NULL,
    revoked_at TIMESTAMP NULL,
    pdf_filename VARCHAR(255) NOT NULL,
    issued_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE KEY uq_event_email (event_id, recipient_email),
    INDEX idx_cert_status (status),
    CONSTRAINT fk_certs_event FOREIGN KEY (event_id) REFERENCES events(id) ON DELETE CASCADE,
    CONSTRAINT fk_certs_batch FOREIGN KEY (batch_id) REFERENCES batches(id) ON DELETE CASCADE
);
