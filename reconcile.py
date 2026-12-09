"""Rider COD (Cash on Delivery) reconciliation engine.

Rules (also listed in SUBMIT.md):
  expected   = sum of expected_amount of shipments assigned to the rider.
  collected  = sum of VALID collections the rider recorded against shipments
               assigned to that rider. Duplicates, negative amounts, wrong-rider
               rows, unknown shipments and unreadable amounts are NOT counted;
               each is reported as a mismatch instead.
  difference = collected - expected  (negative = rider is short).
Because only valid rows are counted, difference always equals the sum of the
per-shipment differences of the NOT_COLLECTED / SHORT / OVER mismatches.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_EXPECTED_PATH = BASE_DIR / "Docs" / "p2_expected_cod.csv"
DEFAULT_COLLECTIONS_PATH = BASE_DIR / "Docs" / "p2_collections.csv"

# Reason codes
NOT_COLLECTED = "NOT_COLLECTED"
SHORT = "SHORT"
OVER = "OVER"
DUPLICATE = "DUPLICATE"
NEGATIVE_AMOUNT = "NEGATIVE_AMOUNT"
WRONG_RIDER = "WRONG_RIDER"
UNKNOWN_SHIPMENT = "UNKNOWN_SHIPMENT"
INVALID_AMOUNT = "INVALID_AMOUNT"

EPS = 1e-9


def parse_amount(raw_value) -> float | None:
    """'1,250' -> 1250.0, '-200' -> -200.0, blank/garbage -> None."""
    if isinstance(raw_value, (int, float)):
        return float(raw_value)
    cleaned = str(raw_value).replace(",", "").replace("₹", "").strip()
    try:
        return float(cleaned)
    except ValueError:
        return None


@dataclass(frozen=True)
class CollectionRecord:
    rider_id: str
    shipment_id: str
    amount: float | None
    mode: str
    collected_at: str
    raw_amount: str = ""


@dataclass
class ShipmentMismatch:
    shipment_id: str
    expected_amount: float | None
    collected_amount: float | None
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
    uncounted_amount: float = 0.0  # money logged by this rider but NOT counted (dup/wrong rider/unknown)
    mismatches: list[ShipmentMismatch] = field(default_factory=list)

    @property
    def status(self) -> str:
        if not self.mismatches:
            return "MATCHED"
        if abs(self.difference) < EPS:
            return "BALANCED (ISSUES FLAGGED)"
        return "EXCESS" if self.difference > 0 else "SHORTAGE"


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as f:
        return [{(k or "").strip(): (v or "").strip() for k, v in row.items()}
                for row in csv.DictReader(f)]


def load_expected_cod(path: Path = DEFAULT_EXPECTED_PATH) -> dict[str, tuple[str, float]]:
    """Return mapping: shipment_id -> (rider_id, expected_amount)."""
    expected: dict[str, tuple[str, float]] = {}
    for row in _read_rows(path):
        amount = parse_amount(row["expected_amount"])
        expected[row["shipment_id"].upper()] = (row["rider_id"].upper(), amount or 0.0)
    return expected


def load_collections(path: Path = DEFAULT_COLLECTIONS_PATH) -> list[CollectionRecord]:
    return [
        CollectionRecord(
            rider_id=row["rider_id"].upper(),
            shipment_id=row["shipment_id"].upper(),
            amount=parse_amount(row["amount"]),
            mode=row["mode"].upper(),
            collected_at=row["collected_at"],
            raw_amount=row["amount"],
        )
        for row in _read_rows(path)
    ]


def reconcile_data(
    expected: dict[str, tuple[str, float]],
    collections: list[CollectionRecord],
) -> list[RiderReport]:
    """Pure reconciliation on already-loaded data (used by tests)."""
    reports: dict[str, RiderReport] = {}

    def report(rid: str) -> RiderReport:
        if rid not in reports:
            reports[rid] = RiderReport(rid, 0.0, 0.0, 0.0, 0.0, 0.0, 0)
        return reports[rid]

    def flag(rid, sid, reason, exp, got, diff, details):
        report(rid).mismatches.append(
            ShipmentMismatch(sid, exp, got, diff, reason, details))

    for sid, (rid, amt) in expected.items():
        r = report(rid)
        r.total_expected += amt
        r.expected_shipments += 1

    accepted: dict[str, float] = {}  # shipment_id -> amount counted for its owner

    # Earliest first so the earliest valid entry is the one that counts.
    for rec in sorted(collections, key=lambda c: c.collected_at):
        rid, sid, amt = rec.rider_id, rec.shipment_id, rec.amount
        ctx = f"{rec.mode} at {rec.collected_at}"
        r = report(rid)

        if amt is None:
            flag(rid, sid, INVALID_AMOUNT, None, None, 0.0,
                 f"Unreadable amount '{rec.raw_amount}' ({ctx}); not counted")
        elif amt < 0:
            flag(rid, sid, NEGATIVE_AMOUNT, None, amt, 0.0,
                 f"Negative amount {amt:g} ({ctx}); not counted")
        elif sid not in expected:
            r.uncounted_amount += amt
            flag(rid, sid, UNKNOWN_SHIPMENT, None, amt, 0.0,
                 f"Shipment not in expected COD list; {amt:g} collected ({ctx}); not counted")
        elif expected[sid][0] != rid:
            r.uncounted_amount += amt
            flag(rid, sid, WRONG_RIDER, None, amt, 0.0,
                 f"Assigned to {expected[sid][0]} but collected by {rid}; "
                 f"{amt:g} ({ctx}); not counted for either rider")
        elif sid in accepted:
            r.uncounted_amount += amt
            flag(rid, sid, DUPLICATE, expected[sid][1], amt, 0.0,
                 f"Repeat collection of same shipment, {amt:g} ({ctx}); not counted")
        else:
            accepted[sid] = amt
            r.total_collected += amt
            if rec.mode == "CASH":
                r.cash_collected += amt
            elif rec.mode == "UPI":
                r.upi_collected += amt

    for sid, (owner, exp) in expected.items():
        got = accepted.get(sid)
        if got is None:
            if exp > EPS:
                flag(owner, sid, NOT_COLLECTED, exp, 0.0, -exp,
                     f"Expected {exp:g}, nothing valid collected by {owner}")
        elif got < exp - EPS:
            flag(owner, sid, SHORT, exp, got, got - exp,
                 f"Expected {exp:g}, collected {got:g} (short by {exp - got:g})")
        elif got > exp + EPS:
            flag(owner, sid, OVER, exp, got, got - exp,
                 f"Expected {exp:g}, collected {got:g} (over by {got - exp:g})")

    for r in reports.values():
        r.difference = r.total_collected - r.total_expected
        r.mismatches.sort(key=lambda m: (m.shipment_id, m.reason))
    return [reports[k] for k in sorted(reports)]


def reconcile(
    expected_path: Path = DEFAULT_EXPECTED_PATH,
    collections_path: Path = DEFAULT_COLLECTIONS_PATH,
) -> list[RiderReport]:
    return reconcile_data(load_expected_cod(expected_path), load_collections(collections_path))


if __name__ == "__main__":
    for r in reconcile():
        print(f"{r.rider_id}: expected={r.total_expected:g} collected={r.total_collected:g} "
              f"diff={r.difference:g} [{r.status}]")
        for m in r.mismatches:
            print(f"    {m.shipment_id:8} {m.reason:17} {m.details}")
