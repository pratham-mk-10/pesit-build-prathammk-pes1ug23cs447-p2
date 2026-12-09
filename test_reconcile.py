"""Unit tests for the Rider COD reconciliation engine."""

from reconcile import parse_amount, reconcile


def test_parse_amount_handles_commas_and_negatives():
    assert parse_amount('"1,250"'.strip('"')) == 1250.0
    assert parse_amount("1,250") == 1250.0
    assert parse_amount("-200") == -200.0
    assert parse_amount("0") == 0.0


def test_reconcile_per_rider_totals_and_mismatches():
    reports = {r.rider_id: r for r in reconcile()}
    assert set(reports.keys()) == {"R1", "R2", "R3", "R4", "R5"}

    # R1: 7199 expected, 10549 collected (+3350: SF3005 duplicate + SF3022 wrong rider)
    r1 = reports["R1"]
    assert r1.total_expected == 7199.0
    assert r1.total_collected == 10549.0
    assert r1.difference == 3350.0
    assert {m.shipment_id for m in r1.mismatches} == {"SF3005", "SF3022"}

    # R2: clean match including SF3100 with 0 expected
    r2 = reports["R2"]
    assert r2.total_expected == 5447.0
    assert r2.total_collected == 5447.0
    assert r2.difference == 0.0
    assert r2.mismatches == []
    assert r2.status == "MATCHED"

    # R3: 2695 expected, 3046 collected (SF3022 missing, SF3999 unknown)
    r3 = reports["R3"]
    assert r3.total_expected == 2695.0
    assert r3.total_collected == 3046.0
    assert r3.difference == 351.0
    assert {m.shipment_id for m in r3.mismatches} == {"SF3022", "SF3999"}

    # R4: 2646 expected, 2047 collected (SF3003 shortfall, SF3023 missing, SF3007 negative+wrong rider)
    r4 = reports["R4"]
    assert r4.total_expected == 2646.0
    assert r4.total_collected == 2047.0
    assert r4.difference == -599.0
    assert {m.shipment_id for m in r4.mismatches} == {"SF3003", "SF3007", "SF3023"}

    # R5: net difference is 0, but still has 2 mismatches (SF3009 double collection, SF3024 missing)
    r5 = reports["R5"]
    assert r5.total_expected == 4296.0
    assert r5.total_collected == 4296.0
    assert r5.difference == 0.0
    assert r5.status == "MISMATCH (NET ZERO)"
    assert {m.shipment_id for m in r5.mismatches} == {"SF3009", "SF3024"}
