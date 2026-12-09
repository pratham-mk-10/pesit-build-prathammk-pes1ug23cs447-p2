# P2 – Rider COD cash reconciliation

## How to run

```
pip install -r requirements.txt && python app.py
```

Then open **http://127.0.0.1:5000/**

The CSVs are read from `Docs/` (relative to the code) on every page load, so editing them and refreshing the browser is enough. Tests: `python -m pytest -q`.

## Assumptions I made

- **Expected** = sum of `expected_amount` of shipments assigned to the rider. **Collected** = sum of *valid* collections made by the *assigned* rider. **Difference** = collected − expected (negative = rider is short).
- Only valid rows count as collected, so the difference always equals the sum of the per-shipment gaps. Everything else is listed as a mismatch with a reason and is not counted:
  - `DUPLICATE`: the same shipment collected more than once by its rider. The **earliest** entry counts, later ones are flagged. I use this one label both for an exact repeat (SF3005, same time and amount) and for a re-log at a different time (SF3009, 12:56 and 19:00), because I cannot tell from the data which one is "real".
  - `NEGATIVE_AMOUNT`: a negative amount (SF3007, −200) is treated as a reversal or entry error, not cash, and is not counted. If the shipment also belongs to another rider, the detail text says so.
  - `WRONG_RIDER`: collected by a rider other than the assigned one (SF3022, R1 vs R3). It is not counted for either rider. If the amount also differs from the expected one (R1 logged 1250, expected 299), the reason becomes `WRONG_RIDER + AMOUNT_MISMATCH`. The assigned rider shows `NOT_COLLECTED` with a note saying which rider logged what, and the money appears under the collecting rider's "Positive amounts logged but not counted".
  - `UNKNOWN_SHIPMENT`: shipment not in the expected file (SF3999, 650). Not counted.
  - `SHORT` / `OVER`: collected differs from expected (e.g. SF3003 collected 399 vs 499). No tolerance is applied.
  - `NOT_COLLECTED`: expected amount > 0 and nothing valid collected.
  - `INVALID_AMOUNT`: amount not readable as a number; flagged, not counted.
- A shipment with expected amount 0 (SF3100, treated as prepaid or zero-value) is not a mismatch unless something is collected for it.
- Amounts like `"1,250"` are parsed as 1250. Cash and UPI both count as collected; the split is shown.
- IDs are trimmed and case-insensitive. A duplicate shipment ID or a bad amount in the expected file produces a visible "Data warnings" box (last duplicate row wins; a bad amount is treated as 0). Blank rider or shipment IDs in collections show as `(BLANK)`.
- The whole file is treated as one day; no cut-off time is applied.

## One thing the AI got wrong and how I caught it

Another AI tool rewrote my reconciliation engine so that "collected" was the sum of **every** row a rider logged, including duplicates, the −200 reversal, wrong-rider rows and the unknown shipment SF3999. R1 showed +3350 excess although they collected exactly what was expected, R3 showed +351 excess when they were really 299 short, and R5 showed a net zero that hid an uncollected shipment. Its tests passed because they had been written to assert those same wrong totals. I caught it by re-adding the expected totals by hand for each rider (R1 = 2100+2100+1250+499+1250 = 7199) and noticing that the report's totals disagreed with the shipments it listed as mismatched. I fixed the engine and added a test that every rider's difference equals the sum of their shipment gaps.

## One bug I hit and how I fixed it

The −200 row for SF3007 (logged by R4, but the shipment belongs to R3) was only labelled `NEGATIVE_AMOUNT`. The rule checks "negative" first, so the fact that the shipment was also assigned to a different rider was lost. Reviewing the report row by row showed it. I kept the single reason code but now add the wrong-rider or unknown-shipment note to the detail text. I also hardened the loaders (missing columns, duplicate expected IDs, text-based timestamp sorting), with tests for each.

## What I would do with more time

- One row per reason where a row has several problems, instead of a single primary reason.
- Cut-off times and a per-day filter, plus a date picker.
- Configurable tolerance for small differences, and a configurable rule for which duplicate wins (earliest vs latest).
- CSV export, a file-upload box, and sorting and filtering in the tables.
- Per-rider drill-down showing every raw collection row, and treat a negative as a refund that offsets the original collection if that is what finance intends.
- Run on a schedule and compare with the previous day.
