"""Rider COD (Cash on Delivery) reconciliation engine.

Loads expected COD amounts and actual rider collections from relative repo paths
and produces per-rider totals, differences, and shipment-level mismatch reasons.
"""

from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_EXPECTED_PATH = BASE_DIR / "Docs" / "p2_expected_cod.csv"
DEFAULT_COLLECTIONS_PATH = BASE_DIR / "Docs" / "p2_collections.csv"


def parse_amount(raw_value: str | int | float) -> float:
    """Parse a currency/number string such as '"1,250"' or '-200' into a float."""
    if isinstance(raw_value, (int, float)):
        return float(raw_value)
    cleaned = str(raw_value).replace(",", "").strip()
    if not cleaned:
        return 0.0
    return float(cleaned)


@dataclass(frozen=True)
class CollectionRecord:
    rider_id: str
    shipment_id: str
    amount: float
    mode: str
    collected_at: str


@dataclass
class ShipmentMismatch:
    shipment_id: str
    expected_amount: float
    collected_amount: float
    difference: float
    reason: str
    details: str = ""


@dataclass
class RiderReport:
    rider_id: str
    total_expected: float
    total_collected: float
    difference: float
    cash_collected: float
    upi_collected: float
    expected_shipments: int
    mismatches: list[ShipmentMismatch] = field(default_factory=list)

    @property
    def status(self) -> str:
        if not self.mismatches:
            return "MATCHED"
        if abs(self.difference) < 1e-9:
            return "MISMATCH (NET ZERO)"
        return "EXCESS" if self.difference > 0 else "SHORTAGE"


def load_expected_cod(path: Path = DEFAULT_EXPECTED_PATH) -> dict[str, tuple[str, float]]:
    """Return mapping: shipment_id -> (rider_id, expected_amount)."""
    expected: dict[str, tuple[str, float]] = {}
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            shipment_id = row["shipment_id"].strip()
            rider_id = row["rider_id"].strip()
            amount = parse_amount(row["expected_amount"])
            expected[shipment_id] = (rider_id, amount)
    return expected


def load_collections(path: Path = DEFAULT_COLLECTIONS_PATH) -> list[CollectionRecord]:
    """Load all rider collection rows from CSV."""
    records: list[CollectionRecord] = []
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            records.append(
                CollectionRecord(
                    rider_id=row["rider_id"].strip(),
                    shipment_id=row["shipment_id"].strip(),
                    amount=parse_amount(row["amount"]),
                    mode=row["mode"].strip().upper(),
                    collected_at=row["collected_at"].strip(),
                )
            )
    return records


def _classify_collection_anomaly(
    records: list[CollectionRecord],
    expected_amount: float,
    expected_rider: str | None,
    current_rider: str,
) -> tuple[str, str]:
    """Return (short_reason, human_details) for a mismatched shipment on current_rider."""
    reasons: list[str] = []
    details_parts: list[str] = []
    collected_sum = sum(r.amount for r in records)

    if any(r.amount < 0 for r in records):
        reasons.append("Negative amount")
        neg_vals = [f"{r.amount:g} ({r.mode})" for r in records if r.amount < 0]
        details_parts.append(f"Negative entry recorded: {', '.join(neg_vals)}")

    if expected_rider is None:
        reasons.append("Unknown shipment")
        details_parts.append("Shipment ID not found in expected COD list")
    elif expected_rider != current_rider:
        reasons.append("Wrong rider")
        details_parts.append(
            f"Assigned to {expected_rider} (expected {expected_amount:g}), collected by {current_rider}"
        )

    if len(records) > 1:
        unique_rows = {(r.amount, r.mode, r.collected_at) for r in records}
        if len(unique_rows) < len(records):
            reasons.append("Exact duplicate log")
            details_parts.append(
                f"{len(records)} identical entries logged at {records[0].collected_at}"
            )
        else:
            reasons.append("Multiple collections")
            times = ", ".join(r.collected_at for r in records)
            details_parts.append(f"{len(records)} entries logged at: {times}")

    if expected_rider == current_rider and abs(collected_sum - expected_amount) > 1e-9:
        if "Exact duplicate log" not in reasons and "Multiple collections" not in reasons:
            if collected_sum < expected_amount:
                reasons.append("Amount shortfall")
            else:
                reasons.append("Amount excess")
            details_parts.append(
                f"Expected {expected_amount:g}, recorded {collected_sum:g} "
                f"via {', '.join(r.mode for r in records)}"
            )

    if not reasons:
        reasons.append("Mismatch")
        details_parts.append(f"Expected {expected_amount:g}, recorded {collected_sum:g}")

    return " + ".join(reasons), "; ".join(details_parts)


def reconcile(
    expected_path: Path = DEFAULT_EXPECTED_PATH,
    collections_path: Path = DEFAULT_COLLECTIONS_PATH,
) -> list[RiderReport]:
    """Run full COD reconciliation and return sorted per-rider reports."""
    expected_by_shipment = load_expected_cod(expected_path)
    collections = load_collections(collections_path)

    # Group expected shipments by rider
    expected_by_rider: dict[str, dict[str, float]] = defaultdict(dict)
    for shipment_id, (rider_id, amount) in expected_by_shipment.items():
        expected_by_rider[rider_id][shipment_id] = amount

    # Group actual collections by (rider_id, shipment_id)
    collected_by_rider_shipment: dict[str, dict[str, list[CollectionRecord]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for rec in collections:
        collected_by_rider_shipment[rec.rider_id][rec.shipment_id].append(rec)

    all_riders = sorted(set(expected_by_rider.keys()) | set(collected_by_rider_shipment.keys()))
    reports: list[RiderReport] = []

    for rider_id in all_riders:
        rider_expected = expected_by_rider.get(rider_id, {})
        rider_collected = collected_by_rider_shipment.get(rider_id, {})

        total_expected = sum(rider_expected.values())
        all_rider_records: Iterable[CollectionRecord] = (
            rec for recs in rider_collected.values() for rec in recs
        )
        total_collected = 0.0
        cash_collected = 0.0
        upi_collected = 0.0
        for rec in all_rider_records:
            total_collected += rec.amount
            if rec.mode == "CASH":
                cash_collected += rec.amount
            elif rec.mode == "UPI":
                upi_collected += rec.amount

        mismatches: list[ShipmentMismatch] = []
        all_shipments = sorted(set(rider_expected.keys()) | set(rider_collected.keys()))

        for shipment_id in all_shipments:
            exp_amt = rider_expected.get(shipment_id, 0.0)
            recs = rider_collected.get(shipment_id, [])
            col_amt = sum(r.amount for r in recs)

            if shipment_id in rider_expected and not recs:
                if abs(exp_amt) < 1e-9:
                    # Expected 0 (prepaid) and nothing collected -> valid match
                    continue
                # Check if another rider collected it
                other_riders = [
                    r.rider_id
                    for r in collections
                    if r.shipment_id == shipment_id and r.rider_id != rider_id
                ]
                detail = "No collection recorded by assigned rider"
                if other_riders:
                    detail += f" (recorded under {', '.join(sorted(set(other_riders)))})"
                mismatches.append(
                    ShipmentMismatch(
                        shipment_id=shipment_id,
                        expected_amount=exp_amt,
                        collected_amount=0.0,
                        difference=-exp_amt,
                        reason="Missing collection",
                        details=detail,
                    )
                )
                continue

            if shipment_id not in rider_expected and recs:
                expected_info = expected_by_shipment.get(shipment_id)
                exp_rider = expected_info[0] if expected_info else None
                exp_for_shipment = expected_info[1] if expected_info else 0.0
                reason, details = _classify_collection_anomaly(
                    recs, exp_for_shipment, exp_rider, rider_id
                )
                mismatches.append(
                    ShipmentMismatch(
                        shipment_id=shipment_id,
                        expected_amount=0.0,
                        collected_amount=col_amt,
                        difference=col_amt,
                        reason=reason,
                        details=details,
                    )
                )
                continue

            # Shipment is expected on this rider and has at least one collection record
            if len(recs) > 1 or abs(col_amt - exp_amt) > 1e-9 or any(r.amount < 0 for r in recs):
                reason, details = _classify_collection_anomaly(
                    recs, exp_amt, rider_id, rider_id
                )
                mismatches.append(
                    ShipmentMismatch(
                        shipment_id=shipment_id,
                        expected_amount=exp_amt,
                        collected_amount=col_amt,
                        difference=col_amt - exp_amt,
                        reason=reason,
                        details=details,
                    )
                )

        reports.append(
            RiderReport(
                rider_id=rider_id,
                total_expected=total_expected,
                total_collected=total_collected,
                difference=total_collected - total_expected,
                cash_collected=cash_collected,
                upi_collected=upi_collected,
                expected_shipments=len(rider_expected),
                mismatches=mismatches,
            )
        )

    return reports
