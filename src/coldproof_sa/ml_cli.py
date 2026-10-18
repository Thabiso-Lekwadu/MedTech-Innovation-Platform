"""`coldproof-ml`: the breakdown model's pipeline from the command line.

For installations that schedule work outside the API process (Windows Task
Scheduler, cron) with ``COLDPROOF_ML_AUTO=0`` set on the service. Every
command reads the same store and registry the service uses.

    uv run coldproof-ml run              # retrain if due, otherwise score; check drift
    uv run coldproof-ml run --force      # retrain now, whatever the policy says
    uv run coldproof-ml status           # what is in production and what is due
    uv run coldproof-ml models           # every registered version and its stage
    uv run coldproof-ml promote v0003 --reason "roll back after drift"

A scheduled task every hour running `coldproof-ml run` gives the same
behaviour as the in-service worker.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from pathlib import Path

from coldproof_sa.lib.breakdown.config import DEFAULT_CONFIG
from coldproof_sa.lib.breakdown.registry import ModelRegistry
from coldproof_sa.lib.breakdown.service import BreakdownService, store_data_source

ROOT = Path(__file__).resolve().parents[2]


def _service(args) -> BreakdownService:
    from coldproof_sa.lib.store import ColdProofStore

    db = args.store or os.environ.get("COLDPROOF_DB") or str(ROOT / "data" / "coldproof.sqlite3")
    registry = args.registry or os.environ.get("COLDPROOF_ML_REGISTRY") or str(
        ROOT / "data" / "06_models" / "breakdown")
    svc = BreakdownService(ModelRegistry(registry), store_data_source(ColdProofStore(db)),
                           DEFAULT_CONFIG)
    svc.restore()
    return svc


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-7s | %(message)s")
    parser = argparse.ArgumentParser(prog="coldproof-ml", description=__doc__.split("\n")[0])
    parser.add_argument("--store", help="path to coldproof.sqlite3 (default: COLDPROOF_DB)")
    parser.add_argument("--registry", help="model registry folder (default: data/06_models/breakdown)")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="retrain if due, otherwise score; then check drift")
    run.add_argument("--force", action="store_true", help="retrain now")
    sub.add_parser("status")
    sub.add_parser("models")
    promote = sub.add_parser("promote", help="put a registered version into production")
    promote.add_argument("version")
    promote.add_argument("--reason", required=True)
    args = parser.parse_args(argv)

    svc = _service(args)
    if args.command == "run":
        if args.force:
            result = {"train": svc.train("manual")}
        else:
            result = svc.tick()
            if "train" not in result and svc.registry.production_version():
                result["drift"] = (svc.state.last_drift or svc.check_drift() or {}).get("reasons")
        _print(result)
        failed = (result.get("train") or {}).get("status") == "failed"
        return 1 if failed else 0
    if args.command == "status":
        _print(svc.status())
        return 0
    if args.command == "models":
        _print({"production": svc.registry.production_version(),
                "versions": svc.registry.versions()})
        return 0
    if args.command == "promote":
        _print(svc.registry.promote(args.version, reason=f"manual: {args.reason}"))
        return 0
    return 2                                                     # pragma: no cover


if __name__ == "__main__":                                       # pragma: no cover
    sys.exit(main())
