"""Entry point to start the Bulk Certificate Generator & QR Verifier web app."""

from __future__ import annotations

import argparse

from app.config import get_settings
from app.server import build_server


def main() -> None:
    parser = argparse.ArgumentParser(description="Bulk Certificate Generator & QR Verifier")
    parser.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8000, help="Bind port (default: 8000)")
    parser.add_argument(
        "--public-url",
        default=None,
        help="Public base URL encoded inside QR codes (defaults to http://HOST:PORT)",
    )
    args = parser.parse_args()

    settings = get_settings(host=args.host, port=args.port, public_base_url=args.public_url)
    server, _, cfg = build_server(settings)
    print(f"CertVerify server running at http://{cfg.host}:{cfg.port}")
    print(f"QR codes encode public URL base: {cfg.public_base_url}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down server...")
        server.shutdown()


if __name__ == "__main__":
    main()
