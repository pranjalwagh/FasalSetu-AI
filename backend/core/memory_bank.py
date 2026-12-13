"""Taluka storm cluster Memory Bank (local JSON emulator + optional Firestore)."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from geopy.distance import geodesic

from backend.config import get_settings, load_policy_config

logger = logging.getLogger(__name__)


class MemoryBank:
    """Stores and queries verified regional peril clusters within policy.yaml radius."""

    def __init__(
        self,
        storage_path: Path | None = None,
        policy_path: Path | None = None,
    ) -> None:
        settings = get_settings()
        self.storage_path = storage_path or (settings.local_data_dir / "memory_bank.json")
        self.policy_path = policy_path
        self._use_local = settings.USE_LOCAL_EMULATOR

    def _load_thresholds(self) -> tuple[float, int, float]:
        cfg = load_policy_config(self.policy_path)
        thresholds = cfg.get("evidence_thresholds", {})
        radius_km = float(thresholds.get("cluster_radius_km", 5.0))
        min_claims = int(thresholds.get("cluster_min_verified_claims", 3))
        boost = float(thresholds.get("cluster_confidence_boost", 0.12))
        return radius_km, min_claims, boost

    def _read_records(self) -> list[dict[str, Any]]:
        if not self._use_local:
            records = self._read_firestore_records()
            if records is not None:
                return records

        if not self.storage_path.exists():
            return []
        try:
            with self.storage_path.open("r", encoding="utf-8") as f:
                data = json.load(f)
            return data if isinstance(data, list) else []
        except Exception as exc:
            logger.warning("Failed to read memory_bank.json: %s", exc)
            return []

    def _write_records(self, records: list[dict[str, Any]]) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        with self.storage_path.open("w", encoding="utf-8") as f:
            json.dump(records, f, indent=2)

    def _read_firestore_records(self) -> list[dict[str, Any]] | None:
        try:
            from google.cloud import firestore

            settings = get_settings()
            client = firestore.Client(
                project=settings.GOOGLE_CLOUD_PROJECT,
                database=settings.FIRESTORE_DATABASE,
            )
            docs = client.collection("taluka_memory_bank").stream()
            return [doc.to_dict() for doc in docs]
        except Exception as exc:
            logger.warning("Firestore Memory Bank unavailable, using local fallback: %s", exc)
            return None

    def _write_firestore_record(self, record: dict[str, Any]) -> bool:
        try:
            from google.cloud import firestore

            settings = get_settings()
            client = firestore.Client(
                project=settings.GOOGLE_CLOUD_PROJECT,
                database=settings.FIRESTORE_DATABASE,
            )
            client.collection("taluka_memory_bank").document(record["claim_id"]).set(record)
            return True
        except Exception as exc:
            logger.warning("Firestore write failed, persisting locally: %s", exc)
            return False

    def record_verified_claim(
        self,
        claim_id: str,
        taluka: str,
        district: str,
        peril: str,
        lat: float,
        lon: float,
        timestamp: Optional[str] = None,
    ) -> dict[str, Any]:
        """Persist a verified claim into the regional cluster memory."""
        record = {
            "claim_id": claim_id,
            "taluka": taluka,
            "district": district,
            "peril": peril,
            "lat": float(lat),
            "lon": float(lon),
            "verified_at": timestamp or datetime.now(timezone.utc).isoformat(),
        }

        if not self._use_local:
            self._write_firestore_record(record)

        records = self._read_records()
        # Idempotent upsert by claim_id
        records = [r for r in records if r.get("claim_id") != claim_id]
        records.append(record)
        self._write_records(records)
        return record

    def query_cluster(
        self,
        peril: str,
        lat: float,
        lon: float,
        taluka: Optional[str] = None,
        radius_km: Optional[float] = None,
    ) -> dict[str, Any]:
        """Find nearby verified claims matching the peril within policy.yaml cluster radius."""
        cfg_radius, min_claims, boost = self._load_thresholds()
        effective_radius = radius_km if radius_km is not None else cfg_radius
        records = self._read_records()

        nearby: list[dict[str, Any]] = []
        for rec in records:
            if rec.get("peril") != peril:
                continue
            rec_lat = rec.get("lat")
            rec_lon = rec.get("lon")
            if rec_lat is None or rec_lon is None:
                continue
            dist_km = geodesic((lat, lon), (float(rec_lat), float(rec_lon))).kilometers
            if dist_km <= effective_radius:
                nearby.append({**rec, "distance_km": round(dist_km, 2)})

        count = len(nearby)
        boost_applied = count >= min_claims
        location_label = taluka or (nearby[0]["taluka"] if nearby else "nearby area")

        return {
            "count": count,
            "min_required": min_claims,
            "radius_km": effective_radius,
            "cluster_boost_applied": boost_applied,
            "confidence_boost": boost if boost_applied else 0.0,
            "summary": (
                f"{count} verified {peril} claims within {effective_radius:.1f} km in {location_label}"
                if count > 0
                else f"No prior verified {peril} cluster within {effective_radius:.1f} km"
            ),
            "claims": nearby,
        }

    def get_clusters_summary(self) -> list[dict[str, Any]]:
        """Aggregate verified claims by (district, taluka, peril) for the Adjuster Console."""
        _, min_claims, _ = self._load_thresholds()
        records = self._read_records()
        grouped: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
        for rec in records:
            key = (
                str(rec.get("district", "Unknown")),
                str(rec.get("taluka", "Unknown")),
                str(rec.get("peril", "other")),
            )
            grouped.setdefault(key, []).append(rec)

        summaries: list[dict[str, Any]] = []
        for (district, taluka, peril), items in grouped.items():
            summaries.append(
                {
                    "district": district,
                    "taluka": taluka,
                    "peril": peril,
                    "verified_count": len(items),
                    "cluster_active": len(items) >= min_claims,
                    "claim_ids": [i.get("claim_id") for i in items],
                }
            )
        return summaries

    def seed_demo_clusters(self) -> list[dict[str, Any]]:
        """Seed 3 pre-verified Niphad Taluka hailstorm claims within 3 km of Gat #42."""
        seed_items = [
            {
                "claim_id": "PMFBY-2026-0901",
                "taluka": "Niphad",
                "district": "Nashik",
                "peril": "hailstorm",
                "lat": 20.1612,
                "lon": 74.0021,
            },
            {
                "claim_id": "PMFBY-2026-0902",
                "taluka": "Niphad",
                "district": "Nashik",
                "peril": "hailstorm",
                "lat": 20.1695,
                "lon": 74.0104,
            },
            {
                "claim_id": "PMFBY-2026-0903",
                "taluka": "Niphad",
                "district": "Nashik",
                "peril": "hailstorm",
                "lat": 20.1578,
                "lon": 74.0145,
            },
        ]
        seeded = []
        for item in seed_items:
            seeded.append(self.record_verified_claim(**item))
        return seeded
