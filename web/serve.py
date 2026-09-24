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


def installation_problems() -> list[str]:
    """Files the platform needs from its installed packages, checked before
    serving. A package folder inside a cloud-synced directory (OneDrive,
    Dropbox) can lose files while the sync client works on them; the first
    sign is a "Something went wrong" page on whichever screen needs one."""
    import django

    base = Path(django.__file__).resolve().parent
    needed = ["forms/templates/django/forms/widgets/select.html",
              "forms/templates/django/forms/widgets/input.html",
              "forms/templates/django/forms/widgets/select_option.html",
              "forms/templates/django/forms/widgets/attrs.html",
              "contrib/auth/password_validation.py"]
    missing = [n for n in needed if not (base / n).is_file()]
    out = [f"missing from the installed Django package: {n}" for n in missing]
    if any(part.lower().startswith(("onedrive", "dropbox")) for part in WEB.parts):
        out.append("the project sits in a cloud-synced folder; move it to a local "
                   "folder such as C:\\ColdProof (see docs/PRODUCTION_READINESS.md)")
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--port", type=int, default=8080)
    ap.add_argument("--threads", type=int, default=8)
    args = ap.parse_args()

    from waitress import serve

    problems = installation_problems()
    for p in problems:
        print(f"[platform] WARNING: {p}")
    if any(p.startswith("missing") for p in problems):
        print("[platform] The installation is damaged. Repair it with:\n"
              "           uv sync --extra app --extra web --reinstall\n"
              "           then start the platform again.")
        sys.exit(2)

    from coldproof_web.wsgi import application

    print(f"[platform] ColdProof SA platform on http://127.0.0.1:{args.port}/  (Ctrl+C to stop)")
    serve(application, host="127.0.0.1", port=args.port, threads=args.threads,
          ident="ColdProof", clear_untrusted_proxy_headers=True)


if __name__ == "__main__":
    main()
