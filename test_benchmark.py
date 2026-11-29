import sqlite3, unittest
from datetime import date
from decimal import Decimal as D
from oas import Factory, seed, convert, ShortageError

class Benchmark(unittest.TestCase):
    def test_section5_end_to_end(self):
        f = Factory(); seed(f); M = "Murukku 200 g"
        f.purchase("Flour", 60, 4500)                                                   # 1
        run = f.run_production(M, {"Flour": 40, "Cooking oil": "10.5", "Spice mix": "1.2",
                                   "200 g pouch": 194, "Carton": 9}, good=188, damaged=6)  # 2, 3
        self.assertEqual(f.balance("Flour"), 120); self.assertEqual(f.balance("Cooking oil"), D("19.5"))
        self.assertEqual(f.balance("200 g pouch"), 306); self.assertEqual(f.balance(M), 238)
        rep = {r["name"]: r for r in f.run_report(run)}
        self.assertEqual((D(rep[M]["var_pct"]), rep[M]["flagged"]), (D("-6.00"), 1))
        self.assertEqual((D(rep["Cooking oil"]["var_pct"]), rep["Cooking oil"]["flagged"]), (D("5.00"), 1))
        self.assertEqual(rep["Flour"]["flagged"], 0)
        a = f.place_order("Retailer A", "Salesman A", {M: 150}, client_id="uuid-1")      # 4
        self.assertEqual(f.place_order("Retailer A", "Salesman A", {M: 150}, client_id="uuid-1"), a)  # idempotent sync
        self.assertEqual(f.approve(a), ("APPROVED", {}))
        inv = f.invoice(a, on=date(2026, 11, 29)); f.dispatch(inv)                       # 5
        row = f.sales_register()[0]
        self.assertEqual((row["no"], row["taxable"], row["cgst"], row["sgst"], row["igst"], row["total"]),
                         ("2026-27/0001", 750000, 18750, 18750, 0, 787500))
        self.assertEqual(f.balance(M), 88)
        b = f.place_order("Distributor B", "Salesman B", {M: 120})                       # 6
        status, short = f.approve(b)
        self.assertEqual((status, short), ("ON_HOLD_SHORTAGE", {M: 32}))
        self.assertEqual(f.suggest_batches(M, short[M]), 1)
        self.assertEqual(f.tax("Karnataka", 600000), (0, 0, 30000))                     # IGST path
        f.pay(inv, 400000); self.assertEqual(f.outstanding("Retailer A"), 387500)        # 7
        f.add_overheads(run, 120000, 60000)                                             # 8
        c = f.cost_per_packet(run)
        self.assertEqual((c["total"], c["per_packet"]), (D("5855.00"), D("31.14")))
        self.assertIn("2026-27/0001", f.to_csv(f.sales_register()))                      # 9

    def test_ledger_is_append_only(self):
        f = Factory(); seed(f)
        with self.assertRaises(sqlite3.DatabaseError): f.db.execute("UPDATE ledger SET qty='999'")
        with self.assertRaises(sqlite3.DatabaseError): f.db.execute("DELETE FROM ledger")

    def test_failed_run_rolls_back(self):
        f = Factory(); seed(f)
        with self.assertRaises(ShortageError): f.run_production("Murukku 200 g", {"Flour": 40, "Cooking oil": 99}, good=1)
        self.assertEqual(f.balance("Flour"), 100)

    def test_units(self):
        self.assertEqual(convert("1.5", "kg", "g"), 1500); self.assertEqual(convert(9, "carton", "packet"), 180)

if __name__ == "__main__": unittest.main()
