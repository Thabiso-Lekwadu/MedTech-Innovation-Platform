"""Serve the platform on this computer's loopback address.

    uv run python web/serve.py            http://127.0.0.1:8080
    uv run python web/serve.py --port 9000

Waitress is a production WSGI server that runs the same on Windows and Linux.
It is bound to 127.0.0.1 deliberately: the platform speaks plain HTTP here, so
it must not be reachable from the network until it sits behind TLS (see
docs/PLATFORM.md, "Moving off this computer").
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

WEB = Path(__file__).resolve().parent
sys.path.insert(0, str(WEB))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "coldproof_web.settings")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()

    from waitress import serve

    from coldproof_web.wsgi import application

    print(f"[platform] ColdProof SA platform on http://127.0.0.1:{args.port}/  (Ctrl+C to stop)")
    serve(application, host="127.0.0.1", port=args.port, threads=args.threads,
          ident="ColdProof", clear_untrusted_proxy_headers=True)


if __name__ == "__main__":
    main()
