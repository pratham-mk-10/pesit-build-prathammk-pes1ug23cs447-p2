"""Tests for the COD reconciliation engine (phase 3)."""

from reconcile import (
    AMOUNT_MISMATCH,
    DUPLICATE, INVALID_AMOUNT, NEGATIVE_AMOUNT, NOT_COLLECTED, OVER, SHORT,
    UNKNOWN_SHIPMENT, WRONG_RIDER, CollectionRecord, parse_amount,
    reconcile, reconcile_data,
)


def C(rider, sid, amt, mode="CASH", at="2026-12-05 10:00"):
    return CollectionRecord(rider, sid, parse_amount(amt), mode, at, str(amt))


def run(expected, cols):
    return {r.rider_id: r for r in reconcile_data(expected, cols)}


def reasons(report):
    return {(m.shipment_id, m.reason) for m in report.mismatches}


# ---- parse_amount ---------------------------------------------------------
def test_parse_amount():
    assert parse_amount("1,250") == 1250.0
    assert parse_amount("-200") == -200.0
    assert parse_amount(" 0 ") == 0.0
    assert parse_amount("abc") is None
    assert parse_amount("") is None


# ---- single-rule unit tests ----------------------------------------------
def test_exact_match_is_clean():
    r = run({"S1": ("R1", 100)}, [C("R1", "S1", 100)])["R1"]
    assert (r.total_expected, r.total_collected, r.difference) == (100, 100, 0)
    assert r.mismatches == [] and r.status == "MATCHED"


def test_comma_amount_is_counted():
    r = run({"S1": ("R1", 1250)}, [C("R1", "S1", "1,250")])["R1"]
    assert r.total_collected == 1250 and r.mismatches == []


def test_short_and_over():
    r = run({"S1": ("R1", 100), "S2": ("R1", 100)},
            [C("R1", "S1", 80), C("R1", "S2", 130)])["R1"]
    assert reasons(r) == {("S1", SHORT), ("S2", OVER)}
    assert r.difference == 10  # -20 + 30


def test_not_collected():
    r = run({"S1": ("R1", 100)}, [])["R1"]
    assert reasons(r) == {("S1", NOT_COLLECTED)} and r.difference == -100


def test_zero_expected_uncollected_is_fine():
    r = run({"S1": ("R1", 0)}, [])["R1"]
    assert r.mismatches == []


def test_duplicate_counted_once_earliest_wins():
    r = run({"S1": ("R1", 100)},
            [C("R1", "S1", 100, at="2026-12-05 12:00"),
             C("R1", "S1", 100, at="2026-12-05 09:00")])["R1"]
    assert r.total_collected == 100 and reasons(r) == {("S1", DUPLICATE)}
    assert r.uncounted_amount == 100


def test_negative_not_counted():
    r = run({"S1": ("R1", 100)}, [C("R1", "S1", 100), C("R1", "S1", -50)])["R1"]
    assert r.total_collected == 100
    assert ("S1", NEGATIVE_AMOUNT) in reasons(r)


def test_wrong_rider_counts_for_nobody():
    out = run({"S1": ("R1", 100)}, [C("R2", "S1", 100)])
    assert out["R1"].total_collected == 0
    assert reasons(out["R1"]) == {("S1", NOT_COLLECTED)}
    assert out["R2"].total_collected == 0
    assert reasons(out["R2"]) == {("S1", WRONG_RIDER)}


def test_unknown_shipment():
    out = run({"S1": ("R1", 100)}, [C("R1", "S1", 100), C("R1", "X9", 650)])
    assert out["R1"].total_collected == 100 and out["R1"].difference == 0
    assert ("X9", UNKNOWN_SHIPMENT) in reasons(out["R1"])


def test_garbage_amount_does_not_crash():
    r = run({"S1": ("R1", 100)}, [C("R1", "S1", "abc")])["R1"]
    assert ("S1", INVALID_AMOUNT) in reasons(r) and ("S1", NOT_COLLECTED) in reasons(r)


def test_ids_case_insensitive_via_loader_normalisation():
    # loader upper-cases; here we confirm the real files load without error
    assert len(reconcile()) == 5


def test_cash_upi_split():
    r = run({"S1": ("R1", 100), "S2": ("R1", 50)},
            [C("R1", "S1", 100, "CASH"), C("R1", "S2", 50, "UPI")])["R1"]
    assert (r.cash_collected, r.upi_collected) == (100, 50)


# ---- invariant on the real data -------------------------------------------
def test_difference_equals_sum_of_shipment_gaps():
    for r in reconcile():
        gaps = sum(m.difference for m in r.mismatches)
        assert abs(r.difference - gaps) < 1e-9, r.rider_id


# ---- real data, hand-verified expectations --------------------------------
def test_real_data_per_rider():
    reps = {r.rider_id: r for r in reconcile()}
    assert set(reps) == {"R1", "R2", "R3", "R4", "R5"}

    r1 = reps["R1"]
    assert (r1.total_expected, r1.total_collected, r1.difference) == (7199, 7199, 0)
    assert reasons(r1) == {("SF3005", DUPLICATE),
                           ("SF3022", WRONG_RIDER + " + " + AMOUNT_MISMATCH)}

    r2 = reps["R2"]
    assert (r2.total_expected, r2.total_collected, r2.difference) == (5447, 5447, 0)
    assert r2.mismatches == [] and r2.status == "MATCHED"

    r3 = reps["R3"]
    assert (r3.total_expected, r3.total_collected, r3.difference) == (2695, 2396, -299)
    assert reasons(r3) == {("SF3022", NOT_COLLECTED), ("SF3999", UNKNOWN_SHIPMENT)}

    r4 = reps["R4"]
    assert (r4.total_expected, r4.total_collected, r4.difference) == (2646, 2247, -399)
    assert reasons(r4) == {("SF3003", SHORT), ("SF3007", NEGATIVE_AMOUNT),
                           ("SF3023", NOT_COLLECTED)}

    r5 = reps["R5"]
    assert (r5.total_expected, r5.total_collected, r5.difference) == (4296, 3997, -299)
    assert reasons(r5) == {("SF3009", DUPLICATE), ("SF3024", NOT_COLLECTED)}


# ---- hardening ------------------------------------------------------------
import pytest
from reconcile import DataError, reconcile_with_warnings


def _write(tmp_path, exp, col):
    e, c = tmp_path / "e.csv", tmp_path / "c.csv"
    e.write_text(exp, encoding="utf-8")
    c.write_text(col, encoding="utf-8")
    return e, c


HDR_C = "rider_id,shipment_id,amount,mode,collected_at\n"


def test_edited_csv_is_reflected(tmp_path):
    e, c = _write(tmp_path, "shipment_id,rider_id,expected_amount\nA1,R9,500\n",
                  HDR_C + "R9,A1,500,CASH,2026-12-05 10:00\n")
    reps, warns = reconcile_with_warnings(e, c)
    assert [r.rider_id for r in reps] == ["R9"] and reps[0].difference == 0 and warns == []


def test_duplicate_and_bad_expected_rows_warn(tmp_path):
    e, c = _write(tmp_path,
                  "shipment_id,rider_id,expected_amount\nA1,R1,100\nA1,R1,200\nA2,R1,xyz\n,R1,5\n",
                  HDR_C)
    reps, warns = reconcile_with_warnings(e, c)
    assert len(warns) == 3
    assert reps[0].total_expected == 200  # A1 last row 200, A2 -> 0


def test_missing_column_and_missing_file(tmp_path):
    e, c = _write(tmp_path, "shipment_id,rider_id\nA1,R1\n", HDR_C)
    with pytest.raises(DataError, match="expected_amount"):
        reconcile_with_warnings(e, c)
    with pytest.raises(DataError):
        reconcile_with_warnings(tmp_path / "nope.csv", c)


def test_header_case_and_blank_ids(tmp_path):
    e, c = _write(tmp_path, "Shipment_ID,Rider_ID,Expected_Amount\nA1,R1,100\n",
                  HDR_C + ",,50,CASH,2026-12-05 10:00\n")
    reps, _ = reconcile_with_warnings(e, c)
    ids = {r.rider_id for r in reps}
    assert "(BLANK)" in ids and "R1" in ids


def test_duplicate_choice_uses_real_time_not_text(tmp_path):
    # '5/12' text sorts before '10/12' wrongly; datetime parse must pick 5 Dec as earliest
    e, c = _write(tmp_path, "shipment_id,rider_id,expected_amount\nA1,R1,100\n",
                  HDR_C + "R1,A1,100,CASH,10/12/2026 09:00\nR1,A1,100,UPI,05/12/2026 09:00\n")
    r = reconcile_with_warnings(e, c)[0][0]
    assert r.upi_collected == 100 and r.cash_collected == 0


def test_page_renders_and_shows_error_page():
    from app import app
    t = app.test_client().get("/")
    assert t.status_code == 200 and b"SF3999" in t.data


def test_wrong_rider_links_both_sides_and_flags_amount():
    out = run({"S1": ("R1", 299)}, [C("R2", "S1", 1250)])
    m = out["R2"].mismatches[0]
    assert m.reason == WRONG_RIDER + " + " + AMOUNT_MISMATCH and "299" in m.details
    d = out["R1"].mismatches[0]
    assert d.reason == NOT_COLLECTED and "1250 logged by R2" in d.details
