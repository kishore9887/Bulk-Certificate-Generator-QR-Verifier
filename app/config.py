"""Application configuration and runtime paths."""

from __future__ import annotations

import os
import secrets
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    data_dir: Path
    db_path: Path
    certs_dir: Path
    static_dir: Path
    host: str
    port: int
    public_base_url: str
    secret_key: str


def _load_or_create_secret(data_dir: Path) -> str:
    env_secret = os.environ.get("CERT_SECRET_KEY")
    if env_secret:
        return env_secret
    data_dir.mkdir(parents=True, exist_ok=True)
    secret_file = data_dir / "secret.key"
    if secret_file.exists():
        stored = secret_file.read_text(encoding="utf-8").strip()
        if stored:
            return stored
    generated = secrets.token_hex(32)
    secret_file.write_text(generated, encoding="utf-8")
    return generated


def get_settings(
    data_dir: Path | None = None,
    host: str | None = None,
    port: int | None = None,
    public_base_url: str | None = None,
) -> Settings:
    resolved_data = data_dir or Path(os.environ.get("CERT_DATA_DIR", BASE_DIR / "data"))
    resolved_host = host or os.environ.get("CERT_HOST", "127.0.0.1")
    resolved_port = port if port is not None else int(os.environ.get("CERT_PORT", "8000"))
    resolved_public_url = (
        public_base_url
        or os.environ.get("CERT_PUBLIC_BASE_URL")
        or f"http://{resolved_host}:{resolved_port}"
    ).rstrip("/")

    certs_dir = resolved_data / "certificates"
    certs_dir.mkdir(parents=True, exist_ok=True)

    return Settings(
        base_dir=BASE_DIR,
        data_dir=resolved_data,
        db_path=resolved_data / "certificates.db",
        certs_dir=certs_dir,
        static_dir=BASE_DIR / "static",
        host=resolved_host,
        port=resolved_port,
        public_base_url=resolved_public_url,
        secret_key=_load_or_create_secret(resolved_data),
    )
