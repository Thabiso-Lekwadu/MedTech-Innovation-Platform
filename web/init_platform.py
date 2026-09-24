"""One-time setup: write the platform's keys into `.env`.

Run from the project root:

    uv run python web/init_platform.py

It only ADDS keys that are missing and never changes one that is set, so it is
safe to run again. It prints which keys it wrote, never their values.

Keys written:
  COLDPROOF_WEB_SECRET_KEY  signs sessions and CSRF tokens
  COLDPROOF_SERVICE_TOKEN   shared by the platform and the service
  COLDPROOF_AUDIT_KEY       HMAC key over every audit-trail entry
  COLDPROOF_FIELD_KEY       encrypts second-factor secrets at rest
  COLDPROOF_INGEST_TOKEN    for probes and the MQTT bridge (ingest routes only)

Keeping these in `.env` on the same disk as the database is right for a laptop
demonstration and wrong for a deployment; docs/PLATFORM.md says what replaces it.
"""
from __future__ import annotations

import base64
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV = ROOT / ".env"


def _fernet_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode("ascii")


GENERATORS = {
    "COLDPROOF_WEB_SECRET_KEY": lambda: secrets.token_urlsafe(50),
    "COLDPROOF_SERVICE_TOKEN": lambda: secrets.token_urlsafe(32),
    "COLDPROOF_AUDIT_KEY": lambda: secrets.token_urlsafe(32),
    "COLDPROOF_FIELD_KEY": _fernet_key,
    "COLDPROOF_INGEST_TOKEN": lambda: secrets.token_urlsafe(32),
}


def _present(text: str) -> set[str]:
    found = set()
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            name, value = line.split("=", 1)
            if value.strip():
                found.add(name.strip())
    return found


def main() -> int:
    existing = ENV.read_text(encoding="utf-8") if ENV.exists() else ""
    have = _present(existing) | {k for k in GENERATORS if os.environ.get(k)}
    missing = [k for k in GENERATORS if k not in have]
    if not missing:
        print("[init] All platform keys are already set. Nothing written.")
        return 0
    block = ["", "# --- ColdProof SA platform keys (web/init_platform.py) ---",
             "# Secret. Never commit. Rotating COLDPROOF_AUDIT_KEY makes existing",
             "# audit entries fail verification, so keep the old key with the old log."]
    block += [f"{k}={GENERATORS[k]()}" for k in missing]
    with ENV.open("a", encoding="utf-8") as fh:
        if existing and not existing.endswith("\n"):
            fh.write("\n")
        fh.write("\n".join(block) + "\n")
    print(f"[init] Wrote {', '.join(missing)} to {ENV}")
    print("[init] Next: uv run python web/manage.py migrate")
    print("[init] Then: uv run python web/manage.py create_platform_user <username> --role Administrator")
    return 0


if __name__ == "__main__":
    sys.exit(main())
