"""Check the audit trail from the command line; exit status 1 if broken.

    uv run python web/manage.py verify_audit
"""
from django.core.management.base import BaseCommand

from audit.service import record, verify_chain


class Command(BaseCommand):
    help = "Verify the hash chain and signatures of the platform audit trail."

    def handle(self, *args, **opts):
        result = verify_chain()
        if result["ok"]:
            self.stdout.write(f"Chain intact: {result['entries']} entries. "
                              f"Head {result['head_hash']}")
        else:
            self.stdout.write(f"CHAIN BROKEN at entry {result['first_bad_seq']}: "
                              f"{result['reason']}. {result['entries']} entries before it verify.")
        record("chain_verified", outcome="success" if result["ok"] else "failure",
               detail={"via": "command line", "entries": result["entries"],
                       "first_bad_seq": result["first_bad_seq"]})
        if not result["ok"]:
            raise SystemExit(1)
