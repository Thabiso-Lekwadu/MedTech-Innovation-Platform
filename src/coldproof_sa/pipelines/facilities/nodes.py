"""Facility registry nodes — every possible drop point in the country.

Replaces the seven hard-coded Northern Cape towns with the national list.
"""
from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from coldproof_sa.lib.facilities import (
    SEED_FACILITIES,
    FacilityRegistry,
    province_of,
)
from coldproof_sa.lib.sa_boundary import SA_PROVINCES

logger = logging.getLogger("coldproof_sa")


def fetch_facility_export(facility_params: dict) -> dict:
    """Make the HDX export available, or say plainly that it is not.

    Returns a marker rather than the data so the download is an explicit,
    ordered pipeline step with its own provenance record. Gated by
    `facilities.download` because the export changes on a scale of weeks —
    refreshing it per run is a network dependency bought for nothing.

    Never raises: an unavailable export degrades to the bundled seed set, and
    the marker records which happened.
    """
    target = Path(facility_params["export_path"])

    if target.exists():
        logger.info("[FACILITIES] Export already present at %s (%.1f KB) — reusing.",
                    target, target.stat().st_size / 1024)
        return {"path": str(target), "available": True, "downloaded": False,
                "source": "existing_file"}

    if not facility_params.get("download", False):
        logger.info("[FACILITIES] No export at %s and facilities.download=false. "
                    "The registry will be the bundled seed set (%d verifiable "
                    "depots, hospitals and clinics). Set download=true, or run "
                    "`uv run coldproof-build --facilities`, for the national list.",
                    target, len(SEED_FACILITIES))
        return {"path": str(target), "available": False, "downloaded": False,
                "source": "seed_only",
                "reason": "download disabled and no export on disk"}

    try:
        from coldproof_sa.lib.data_sources import download_facility_export

        local = download_facility_export(facility_params["hdx_dataset"], target.parent)
        if local is None:
            raise RuntimeError("no downloadable GeoJSON or CSV resource found")
        logger.info("[FACILITIES] Downloaded the HDX export -> %s", local)
        return {"path": str(local), "available": True, "downloaded": True,
                "source": "hdx"}
    except Exception as exc:
        logger.warning("[FACILITIES] HDX download failed (%s: %s) — falling back to "
                       "the seed set.", exc.__class__.__name__, exc)
        return {"path": str(target), "available": False, "downloaded": False,
                "source": "seed_only", "reason": f"{exc.__class__.__name__}: {exc}"}


def build_facility_registry(marker: dict, facility_params: dict) -> list[dict]:
    """Build the registry from the export, the seed set, or both."""
    include_seed = bool(facility_params.get("include_seed", True))

    if marker.get("available"):
        registry = FacilityRegistry.from_hdx_export(marker["path"],
                                                    include_seed=include_seed)
    else:
        registry = FacilityRegistry(SEED_FACILITIES if include_seed else [])

    # Exact province assignment where the polygons are available; otherwise the
    # nearest-centroid approximation stands and is reported as approximate.
    boundaries = Path(facility_params.get("province_boundaries_path", ""))
    if boundaries.exists():
        from coldproof_sa.lib.facilities import assign_provinces_exact

        assign_provinces_exact(registry, boundaries)

    rows = []
    for facility in registry:
        province, exact = province_of(facility)
        record = facility.as_dict()
        record["province"] = province
        record["province_is_exact"] = exact
        rows.append(record)

    logger.info("[FACILITIES] Registry: %d facilities from %s.",
                len(rows), registry.source_counts())
    return rows


def facility_registry_table(registry_rows: list[dict]) -> pd.DataFrame:
    """Flat table for inspection and for the audit stage."""
    df = pd.DataFrame([{k: v for k, v in row.items() if k != "tags"}
                       for row in registry_rows])
    if not df.empty:
        df = df.sort_values(["province", "kind", "name"]).reset_index(drop=True)
    return df


def summarise_facility_coverage(registry_rows: list[dict]) -> dict:
    """Coverage by province, kind and source — so a gap is visible, not silent.

    OSM health tagging in South Africa is uneven: urban facilities are well
    covered, rural clinics least so, and rural clinics are exactly what this
    system exists for. Publishing the per-province counts is how that stays
    honest instead of becoming an implicit claim of completeness.
    """
    by_province: dict[str, int] = {}
    by_kind: dict[str, int] = {}
    by_source: dict[str, int] = {}
    approximate_province = 0
    unnamed = 0

    for row in registry_rows:
        by_province[row.get("province", "unknown")] = \
            by_province.get(row.get("province", "unknown"), 0) + 1
        by_kind[row.get("kind", "unknown")] = by_kind.get(row.get("kind", "unknown"), 0) + 1
        by_source[row.get("source", "unknown")] = \
            by_source.get(row.get("source", "unknown"), 0) + 1
        if not row.get("province_is_exact", False):
            approximate_province += 1
        if str(row.get("name", "")).startswith("Unnamed "):
            unnamed += 1

    missing = sorted(set(SA_PROVINCES) - set(by_province))
    total = len(registry_rows)
    report = {
        "total": total,
        "by_province": dict(sorted(by_province.items())),
        "by_kind": dict(sorted(by_kind.items())),
        "by_source": dict(sorted(by_source.items())),
        "provinces_represented": len(set(by_province) & set(SA_PROVINCES)),
        "provinces_missing": missing,
        "unnamed_count": unnamed,
        "unnamed_fraction": round(unnamed / total, 4) if total else 0.0,
        "province_approximate_count": approximate_province,
        "province_approximate_fraction": round(approximate_province / total, 4) if total else 0.0,
        "note": ("Provinces marked approximate were assigned by nearest centroid, "
                 "which is demonstrably wrong near borders — Kimberley is in the "
                 "Northern Cape but sits closer to the Free State centroid. Supply "
                 "facilities.province_boundaries_path for an exact spatial join."),
    }
    logger.info("[FACILITIES] Coverage: %d facilities across %d/9 provinces; "
                "%d unnamed (%.1f%%); %d provinces approximate.",
                total, report["provinces_represented"], unnamed,
                report["unnamed_fraction"] * 100, approximate_province)
    if missing:
        logger.warning("[FACILITIES] No facilities in: %s", ", ".join(missing))
    return report
