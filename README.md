# Order-to-Audit: core engine

Run the benchmark (Python 3.10+, no dependencies): `make benchmark` or `python3 -m unittest -v test_benchmark`

Section 5 is replayed step by step and every "result we will check" is asserted.

## Design
- **Money** is integer paise, **quantities** are `Decimal` (built from strings, never floats).
- **Stock** is an append-only `ledger` (qty + value, source type and id). SQLite triggers block UPDATE/DELETE. Balances are always derived by summing the ledger.
- **Production** runs are atomic: raw and packaging issues plus the finished-goods receipt either all post or none do. Variance is stored per BOM line and for yield, flagged when |variance| > 3%.
- **Sales** flow is order (idempotent `client_id` for offline sync) -> approve (stock check, shortage -> hold and batch suggestion) -> GST invoice (CGST+SGST in Tamil Nadu, IGST otherwise, numbered `FY/0001`) -> dispatch (stock down) -> payments and outstanding.
- **Audit** table logs user and action for every posting.

## Costing method
Weighted-average cost per item, computed from the ledger at issue time (flour: (100x42 + 60x45)/160 = Rs 43.125/kg).
Labour and power are assigned directly to the run (one product per run) and spread over **good** packets.
Benchmark: materials Rs 4,055 + overheads Rs 1,800 = Rs 5,855 / 188 = **Rs 31.14 per packet**, margin Rs 18.86 (37.7%).
FIFO would give about Rs 30.90 because the run would consume the Rs 42 flour first.

## Benchmark notes
- Opening finished goods (50 packets) are valued at an assumed Rs 30/packet.
- Cartons: 9 used for 188 packets means 8 packets are loose. Carton usage is flagged at -10% vs the BOM, which is a reasoned extra flag.
- Pouch issue = 188 good + 6 damaged = 194, so closing is 306 (this is -3%, exactly at tolerance and not flagged).

## Not built yet (next layer)
Web UI and role-based login (Django), invoice PDF, credit-note cancellation, GST summary and ageing reports, owner dashboard, batch/expiry, offline PWA.

## Run the web app
```
pip install django
python manage.py migrate
python manage.py setup_demo     # users + section 5 data up to benchmark step 3
python manage.py runserver
```
Open http://127.0.0.1:8000. Logins (password `demo123`): `salesman_a`, `salesman_b`, `admin`, `production`.
Tests: `python manage.py test web` (web flow, role isolation) and `python -m unittest test_benchmark` (engine).
