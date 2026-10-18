"""Model registry: every trained model version, its card, and which one is live.

A file-based registry on purpose. MLflow's registry is the usual choice for a
central platform, but this system is installed one hospital at a time on an
ordinary computer that may be offline, and `lib/store.py` already explains why
that installation keeps its records in files rather than in a server. The
concepts are the same ones MLflow uses, so moving a central instance to it
later is a change of backend, not of process:

    data/06_models/breakdown/
        registry.json            index: versions, stages, which is production
        v0003/model.joblib       the fitted model
        v0003/card.json          model card: data, provenance, metrics, gate
        v0003/reference.json     drift reference distributions

Stages: ``candidate`` (just trained), ``production`` (serving predictions;
exactly one at a time), ``archived`` (was production), ``rejected`` (failed
the promotion gate, kept for the record).

Integrity: the SHA-256 of each `model.joblib` is written into the index at
registration and checked before every load. A model file that has been
altered or corrupted is refused instead of unpickled, because loading a
pickle runs code.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path

import joblib

STAGES = ("candidate", "production", "archived", "rejected")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _write_json(path: Path, data) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, default=str)
    os.replace(tmp, path)


class RegistryError(RuntimeError):
    pass


class ModelRegistry:
    def __init__(self, root: str | os.PathLike, keep_versions: int = 30):
        self.root = Path(root)
        self.keep_versions = int(keep_versions)
        self._lock = threading.RLock()
        self._cache: dict[str, object] = {}

    # -- index ---------------------------------------------------------
    @property
    def index_path(self) -> Path:
        return self.root / "registry.json"

    def _index(self) -> dict:
        if not self.index_path.exists():
            return {"versions": [], "production": None}
        with open(self.index_path, encoding="utf-8") as fh:
            return json.load(fh)

    def _save(self, index: dict) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        _write_json(self.index_path, index)

    def versions(self) -> list[dict]:
        return list(self._index()["versions"])

    def production_version(self) -> str | None:
        return self._index().get("production")

    def entry(self, version: str) -> dict:
        for v in self._index()["versions"]:
            if v["version"] == version:
                return v
        raise RegistryError(f"No model version '{version}'.")

    # -- writing -------------------------------------------------------
    def register(self, model, card: dict, reference: dict) -> str:
        with self._lock:
            index = self._index()
            number = 1 + max((int(v["version"][1:]) for v in index["versions"]), default=0)
            version = f"v{number:04d}"
            vdir = self.root / version
            vdir.mkdir(parents=True, exist_ok=False)
            joblib.dump(model, vdir / "model.joblib", compress=3)
            card = dict(card, version=version, registered_at=_now())
            _write_json(vdir / "card.json", card)
            _write_json(vdir / "reference.json", reference)
            index["versions"].append({
                "version": version, "stage": "candidate", "registered_at": card["registered_at"],
                "sha256": _sha256(vdir / "model.joblib"),
                "provenance": card.get("provenance", {}).get("label"),
                "c_index": (card.get("metrics", {}).get("candidate") or {}).get("c_index"),
                "integrated_brier": (card.get("metrics", {}).get("candidate") or {}).get(
                    "integrated_brier"),
                "history": [{"at": card["registered_at"], "stage": "candidate"}],
            })
            self._save(index)
            return version

    def _set_stage(self, index: dict, version: str, stage: str, reason: str) -> None:
        for v in index["versions"]:
            if v["version"] == version:
                v["stage"] = stage
                v.setdefault("history", []).append({"at": _now(), "stage": stage,
                                                    "reason": reason})
                return
        raise RegistryError(f"No model version '{version}'.")

    def promote(self, version: str, reason: str = "passed the promotion gate") -> dict:
        with self._lock:
            index = self._index()
            entry = next((v for v in index["versions"] if v["version"] == version), None)
            if entry is None:
                raise RegistryError(f"No model version '{version}'.")
            self._verify(version, entry)
            previous = index.get("production")
            if previous and previous != version:
                self._set_stage(index, previous, "archived", f"replaced by {version}")
            self._set_stage(index, version, "production", reason)
            index["production"] = version
            self._save(index)
            self._prune(index)
            return {"production": version, "previous": previous}

    def reject(self, version: str, reasons: list[str]) -> None:
        with self._lock:
            index = self._index()
            self._set_stage(index, version, "rejected", "; ".join(reasons) or "rejected")
            self._save(index)
            self._prune(index)

    def _prune(self, index: dict) -> None:
        """Remove artefacts of the oldest non-production versions beyond the cap."""
        keep = self.keep_versions
        removable = [v for v in index["versions"] if v["stage"] in ("archived", "rejected")]
        for v in removable[: max(0, len(index["versions"]) - keep)]:
            shutil.rmtree(self.root / v["version"], ignore_errors=True)
            v["artefacts_removed"] = True
        self._save(index)

    # -- reading -------------------------------------------------------
    def _verify(self, version: str, entry: dict) -> Path:
        path = self.root / version / "model.joblib"
        if not path.exists():
            raise RegistryError(f"Model file for {version} is missing.")
        if _sha256(path) != entry.get("sha256"):
            raise RegistryError(f"Model file for {version} does not match its recorded "
                                "SHA-256 and will not be loaded.")
        return path

    def load(self, version: str):
        with self._lock:
            if version in self._cache:
                return self._cache[version]
            path = self._verify(version, self.entry(version))
            model = joblib.load(path)
            self._cache = {version: model}
            return model

    def card(self, version: str) -> dict:
        with open(self.root / version / "card.json", encoding="utf-8") as fh:
            return json.load(fh)

    def reference(self, version: str) -> dict:
        with open(self.root / version / "reference.json", encoding="utf-8") as fh:
            return json.load(fh)

    def production(self):
        """(model, card, reference) for the live version, or None."""
        version = self.production_version()
        if not version:
            return None
        return self.load(version), self.card(version), self.reference(version)


__all__ = ["ModelRegistry", "RegistryError", "STAGES"]
