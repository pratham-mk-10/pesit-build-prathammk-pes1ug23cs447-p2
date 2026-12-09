# Rider COD Cash Reconciliation

A small Flask web app that reconciles what each rider *should* have collected for cash-on-delivery shipments against what they actually recorded. For every rider it shows total expected, total collected, the difference, and the specific shipments that don't match, each with a reason.

## Run it

Requires Python 3.10+.

```
pip install -r requirements.txt
python app.py
```

Open **http://127.0.0.1:5000/**

The data is read from `Docs/p2_expected_cod.csv` and `Docs/p2_collections.csv` on every page load. Edit a CSV and refresh the browser; no restart is needed.

## Test it

```
python -m pytest -q
```

## How it works

| Term | Meaning |
|---|---|
| Expected | Sum of `expected_amount` for shipments assigned to the rider |
| Collected | Sum of valid collections made by the assigned rider |
| Difference | Collected − expected (negative = rider is short) |

Rows that are not valid collections are listed as mismatches and not counted:

| Reason | Meaning |
|---|---|
| `NOT_COLLECTED` | Expected amount, nothing valid collected |
| `SHORT` / `OVER` | Collected differs from expected |
| `DUPLICATE` | Same shipment collected again; the earliest entry counts |
| `NEGATIVE_AMOUNT` | Negative amount, treated as a reversal or entry error |
| `WRONG_RIDER` | Collected by a rider other than the assigned one (`+ AMOUNT_MISMATCH` if the amount also differs); the assigned rider's `NOT_COLLECTED` row names who logged it |
| `UNKNOWN_SHIPMENT` | Shipment not in the expected file |
| `INVALID_AMOUNT` | Amount is not a number |

Data problems in the input files (duplicate expected shipments, bad amounts, missing columns) appear as warnings on the page. See [SUBMIT.md](SUBMIT.md) for all assumptions.

## Files

- `app.py`: Flask page
- `reconcile.py`: reconciliation engine (no web code)
- `test_reconcile.py`: tests
- `Docs/`: problem statement and input CSVs
