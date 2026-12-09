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
from datetime import datetime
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
AMOUNT_MISMATCH = "AMOUNT_MISMATCH"  # appended to WRONG_RIDER when the amount also differs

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


class DataError(Exception):
    """Input file missing or malformed; message is safe to show to the user."""


EXPECTED_COLS = ["shipment_id", "rider_id", "expected_amount"]
COLLECTION_COLS = ["rider_id", "shipment_id", "amount", "mode", "collected_at"]
BLANK = "(BLANK)"

_TIME_FORMATS = ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                 "%d/%m/%Y %H:%M", "%d-%m-%Y %H:%M")


def _time_key(text: str):
    """Sortable key: real datetimes first (chronological), unparseable text after."""
    for fmt in _TIME_FORMATS:
        try:
            return (0, datetime.strptime(text, fmt), "")
        except ValueError:
            pass
    return (1, datetime.min, text)


def _read_rows(path: Path, required: list[str]) -> list[dict[str, str]]:
    try:
        f = path.open("r", encoding="utf-8-sig", newline="")
    except OSError:
        raise DataError(f"Cannot open data file: {path.name}")
    with f:
        reader = csv.DictReader(f)
        headers = [(h or "").strip().lower() for h in (reader.fieldnames or [])]
        missing = [c for c in required if c not in headers]
        if missing:
            raise DataError(f"{path.name} is missing column(s): {', '.join(missing)}")
        return [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
                for row in reader]


def load_expected_cod(path: Path = DEFAULT_EXPECTED_PATH,
                      warnings: list[str] | None = None) -> dict[str, tuple[str, float]]:
    """Return mapping: shipment_id -> (rider_id, expected_amount)."""
    warn = warnings if warnings is not None else []
    expected: dict[str, tuple[str, float]] = {}
    for n, row in enumerate(_read_rows(path, EXPECTED_COLS), start=2):
        sid, rid = row["shipment_id"].upper(), row["rider_id"].upper()
        if not sid or not rid:
            warn.append(f"{path.name} line {n}: blank shipment_id or rider_id; row ignored")
            continue
        amount = parse_amount(row["expected_amount"])
        if amount is None or amount < 0:
            warn.append(f"{path.name} line {n}: {sid} has bad expected_amount "
                        f"'{row['expected_amount']}'; treated as 0")
            amount = 0.0
        if sid in expected:
            warn.append(f"{path.name} line {n}: {sid} appears more than once; "
                        f"last row (rider {rid}, {amount:g}) is used")
        expected[sid] = (rid, amount)
    return expected


def load_collections(path: Path = DEFAULT_COLLECTIONS_PATH) -> list[CollectionRecord]:
    return [
        CollectionRecord(
            rider_id=row["rider_id"].upper() or BLANK,
            shipment_id=row["shipment_id"].upper() or BLANK,
            amount=parse_amount(row["amount"]),
            mode=row["mode"].upper(),
            collected_at=row["collected_at"],
            raw_amount=row["amount"],
        )
        for row in _read_rows(path, COLLECTION_COLS)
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
    misrouted: dict[str, list[tuple[str, float]]] = {}  # shipment_id -> [(other rider, amount)]

    # Earliest first so the earliest valid entry is the one that counts.
    for rec in sorted(collections, key=lambda c: _time_key(c.collected_at)):
        rid, sid, amt = rec.rider_id, rec.shipment_id, rec.amount
        ctx = f"{rec.mode} at {rec.collected_at}"
        r = report(rid)

        if amt is None:
            flag(rid, sid, INVALID_AMOUNT, None, None, 0.0,
                 f"Unreadable amount '{rec.raw_amount}' ({ctx}); not counted")
        elif amt < 0:
            extra = ""
            if sid not in expected:
                extra = "; shipment also not in expected COD list"
            elif expected[sid][0] != rid:
                extra = f"; shipment also assigned to {expected[sid][0]}, not {rid}"
            flag(rid, sid, NEGATIVE_AMOUNT, None, amt, 0.0,
                 f"Negative amount {amt:g} ({ctx}); not counted as cash{extra}")
        elif sid not in expected:
            r.uncounted_amount += amt
            flag(rid, sid, UNKNOWN_SHIPMENT, None, amt, 0.0,
                 f"Shipment not in expected COD list; {amt:g} collected ({ctx}); not counted")
        elif expected[sid][0] != rid:
            r.uncounted_amount += amt
            owner, exp_amt = expected[sid]
            misrouted.setdefault(sid, []).append((rid, amt))
            reason, note = WRONG_RIDER, ""
            if abs(amt - exp_amt) > EPS:
                reason = f"{WRONG_RIDER} + {AMOUNT_MISMATCH}"
                note = f"; amount also differs from expected {exp_amt:g}"
            flag(rid, sid, reason, exp_amt, amt, 0.0,
                 f"Assigned to {owner} but collected by {rid}; "
                 f"{amt:g} ({ctx}){note}; not counted for either rider")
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
                extra = ""
                if sid in misrouted:
                    seen = ", ".join(f"{a:g} logged by {o}" for o, a in misrouted[sid])
                    extra = f"; instead recorded under another rider ({seen})"
                flag(owner, sid, NOT_COLLECTED, exp, 0.0, -exp,
                     f"Expected {exp:g}, nothing valid collected by {owner}{extra}")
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


def reconcile_with_warnings(
    expected_path: Path = DEFAULT_EXPECTED_PATH,
    collections_path: Path = DEFAULT_COLLECTIONS_PATH,
) -> tuple[list[RiderReport], list[str]]:
    warnings: list[str] = []
    expected = load_expected_cod(expected_path, warnings)
    return reconcile_data(expected, load_collections(collections_path)), warnings


def reconcile(
    expected_path: Path = DEFAULT_EXPECTED_PATH,
    collections_path: Path = DEFAULT_COLLECTIONS_PATH,
) -> list[RiderReport]:
    return reconcile_with_warnings(expected_path, collections_path)[0]


if __name__ == "__main__":
    for r in reconcile():
        print(f"{r.rider_id}: expected={r.total_expected:g} collected={r.total_collected:g} "
              f"diff={r.difference:g} [{r.status}]")
        for m in r.mismatches:
            print(f"    {m.shipment_id:8} {m.reason:17} {m.details}")
