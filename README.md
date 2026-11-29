# Order-to-Audit

Order-to-audit prototype for a small food manufacturer (NIT Tiruchirappalli CDI internship task). Salesman order -> GST invoice -> dispatch, linked to recipe-based production through one ledger-based stock model.

## Quick start (single command set)
Python 3.10+ and Django are required.
```
pip install django
python manage.py migrate
python manage.py setup_demo
python manage.py runserver
```
Open http://127.0.0.1:8000

**Test logins** (password `demo123`; change one with `python manage.py changepassword admin`):

| Role | Username | Can do |
| --- | --- | --- |
| Salesman | `salesman_a`, `salesman_b` | place orders, see own orders and status |
| Admin | `admin` | stock check, approve, GST invoice, dispatch, stock summary |
| Production | `production` | stock summary (run screen in progress) |

`setup_demo` loads the section 5 master data and runs benchmark steps 1 to 3, so finished goods start at 238 packets. It is safe to rerun: it never resets existing data or passwords.

**Hosted demo:** not deployed yet. Run locally with the steps above.

## Tests
- `python -m unittest -v test_benchmark` replays all 9 benchmark steps and asserts every "result we will check" (also `make benchmark`).
- `python manage.py test web` covers the order-to-dispatch flow, shortage hold, duplicate-submit safety and role isolation.

## Stack and why
Python 3 with Django and SQLite. Django provides authentication, groups for roles and templates, while the stock, BOM, GST and costing logic lives in a framework-free module (`oas.py`) that is tested on its own. SQLite keeps setup to a few commands, and triggers enforce the append-only ledger.

## Design
- **Money** is integer paise, **quantities** are `Decimal` (built from strings, never floats).
- **Stock** is an append-only `ledger` (qty + value, source type and id). SQLite triggers block UPDATE/DELETE. Balances are always derived by summing the ledger.
- **Production** runs are atomic: raw and packaging issues plus the finished-goods receipt either all post or none do. Variance is stored per BOM line and for yield, flagged when |variance| > 3%.
- **Sales** flow: order (idempotent `client_id`, so offline retries never duplicate) -> approve (stock check; shortage puts the order on hold and suggests batches) -> GST invoice (CGST+SGST in Tamil Nadu, IGST otherwise, numbered `FY/0001`) -> dispatch (stock down) -> payments and outstanding.
- **Audit** table logs user and action for every posting.
- **Roles** are Django groups (salesman, admin, production); each view checks the role and returns 403 otherwise.

## Costing method
Weighted-average cost per item, computed from the ledger at issue time (flour: (100x42 + 60x45)/160 = Rs 43.125/kg).
Labour and power are assigned directly to the run (one product per run) and spread over **good** packets.
Benchmark: materials Rs 4,055 + overheads Rs 1,800 = Rs 5,855 / 188 = **Rs 31.14 per packet**, margin Rs 18.86 (37.7%).
FIFO would give about Rs 30.90 because the run would consume the Rs 42 flour first.

## Benchmark results
All checks pass: flour 120 kg, oil 19.5 L, pouches 306, finished goods 238 then 88, yield -6% flagged, oil +5% flagged, Retailer A invoice Rs 7,875 (7,500 + 187.50 CGST + 187.50 SGST), outstanding Rs 3,875, Distributor B shortage of 32 packets with IGST applying.

Differences and assumptions:
- Opening finished goods (50 packets) are valued at an assumed Rs 30/packet.
- Cartons: 9 used for 188 packets means 8 packets are loose. Carton usage is flagged at -10% vs the BOM, an extra flag beyond the two listed.
- Pouch issue = 188 good + 6 damaged = 194, so closing is 306 (-3% vs plan, exactly at tolerance and not flagged).
- HSN 21069099 is assumed for murukku; GST is 5% as the task states.
- Overheads added after dispatch revalue the remaining stock but do not change the cost of packets already dispatched.

## Status against the scope tiers
**Built:** login with 3 roles, product/customer/raw-material/BOM masters (seeded), mobile order entry, admin approval with stock check, GST invoice and dispatch, production run with automatic stock updates, planned vs actual variance, stock summary, ledger-based stock, payments and outstanding, cost per packet with overheads, audit log.

**In progress:** production run screen, invoice PDF, stock ledger and sales register CSV export.

**Known gaps:** credit-note cancellation, GST summary and ageing reports, owner dashboard, purchase and supplier screens, batch/expiry tracking, offline PWA queue (the idempotent order id is ready for it), hosted deployment.