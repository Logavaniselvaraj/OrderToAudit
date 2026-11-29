"""Order-to-Audit core. Money = integer paise, quantities = Decimal.
Stock = append-only ledger (SQLite triggers forbid UPDATE/DELETE); balances are derived."""
import csv, io, math, sqlite3
from datetime import date
from decimal import Decimal as D, ROUND_HALF_UP

FACTORY_STATE, GST_RATE, TOLERANCE = "Tamil Nadu", D("5"), D("3")  # TOLERANCE in percent
CONV = {("kg", "g"): D(1000), ("l", "ml"): D(1000), ("carton", "packet"): D(20)}

Q = lambda x: D(str(x))                      # never build Decimal from float
def P(x): return int(D(x).quantize(D(1), ROUND_HALF_UP))
def rupees(p): return (D(p) / 100).quantize(D("0.01"))
def fin_year(d): y = d.year if d.month >= 4 else d.year - 1; return f"{y}-{str(y + 1)[2:]}"
def convert(qty, frm, to):
    qty = Q(qty)
    if frm == to: return qty
    if (frm, to) in CONV: return qty * CONV[(frm, to)]
    if (to, frm) in CONV: return qty / CONV[(to, frm)]
    raise ValueError(f"no conversion {frm}->{to}")

class ShortageError(Exception): pass

SCHEMA = """
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, name TEXT UNIQUE, kind TEXT CHECK(kind IN('RAW','PACK','FG')),
  unit TEXT, price_paise INT DEFAULT 0, hsn TEXT, batch_yield TEXT);
CREATE TABLE IF NOT EXISTS bom(product_id INT, item_id INT, qty TEXT, PRIMARY KEY(product_id,item_id));
CREATE TABLE IF NOT EXISTS customers(id INTEGER PRIMARY KEY, name TEXT UNIQUE, state TEXT, gstin TEXT, kind TEXT);
CREATE TABLE IF NOT EXISTS ledger(id INTEGER PRIMARY KEY, item_id INT, qty TEXT, value_paise INT, src_type TEXT, src_id INT,
  at TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TRIGGER IF NOT EXISTS ledger_no_update BEFORE UPDATE ON ledger BEGIN SELECT RAISE(ABORT,'ledger is append-only'); END;
CREATE TRIGGER IF NOT EXISTS ledger_no_delete BEFORE DELETE ON ledger BEGIN SELECT RAISE(ABORT,'ledger is append-only'); END;
CREATE TABLE IF NOT EXISTS purchases(id INTEGER PRIMARY KEY, item_id INT, qty TEXT, rate_paise INT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY, product_id INT, batches INT, expected TEXT, good TEXT, damaged TEXT,
  material_paise INT, labour_paise INT DEFAULT 0, power_paise INT DEFAULT 0);
CREATE TABLE IF NOT EXISTS run_lines(run_id INT, item_id INT, planned TEXT, actual TEXT, var_pct TEXT, flagged INT);
CREATE TABLE IF NOT EXISTS orders(id INTEGER PRIMARY KEY, client_id TEXT UNIQUE, customer_id INT, salesman TEXT, status TEXT);
CREATE TABLE IF NOT EXISTS order_lines(order_id INT, item_id INT, qty TEXT, price_paise INT);
CREATE TABLE IF NOT EXISTS invoices(id INTEGER PRIMARY KEY, no TEXT UNIQUE, order_id INT, customer_id INT, on_date TEXT,
  taxable INT, cgst INT, sgst INT, igst INT, total INT, status TEXT);
CREATE TABLE IF NOT EXISTS payments(id INTEGER PRIMARY KEY, invoice_id INT, amount INT);
CREATE TABLE IF NOT EXISTS audit(id INTEGER PRIMARY KEY, who TEXT, action TEXT, ref TEXT, at TEXT DEFAULT CURRENT_TIMESTAMP);
"""

class Factory:
    def __init__(self, path=":memory:"):
        self.db = sqlite3.connect(path); self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
    def _q(self, sql, *a): return self.db.execute(sql, a)
    def _audit(self, who, action, ref): self._q("INSERT INTO audit(who,action,ref) VALUES(?,?,?)", who, action, str(ref))

    # ---- masters
    def add_item(self, name, kind, unit, price=0, hsn="", batch_yield=None):
        return self._q("INSERT INTO items(name,kind,unit,price_paise,hsn,batch_yield) VALUES(?,?,?,?,?,?)",
                       name, kind, unit, price, hsn, None if batch_yield is None else str(batch_yield)).lastrowid
    def item(self, name): return self._q("SELECT * FROM items WHERE name=?", name).fetchone()
    def set_bom(self, product, lines):
        pid = self.item(product)["id"]
        for n, q in lines.items(): self._q("INSERT INTO bom VALUES(?,?,?)", pid, self.item(n)["id"], str(Q(q)))
    def add_customer(self, name, state, gstin="", kind="RETAIL"):
        return self._q("INSERT INTO customers(name,state,gstin,kind) VALUES(?,?,?,?)", name, state, gstin, kind).lastrowid

    # ---- ledger
    def _post(self, item, qty, value, src, ref):
        self._q("INSERT INTO ledger(item_id,qty,value_paise,src_type,src_id) VALUES(?,?,?,?,?)",
                self.item(item)["id"], str(qty), value, src, ref)
    def balance(self, item):
        return sum((D(r[0]) for r in self._q("SELECT qty FROM ledger WHERE item_id=?", self.item(item)["id"])), D(0))
    def value(self, item):
        return self._q("SELECT COALESCE(SUM(value_paise),0) FROM ledger WHERE item_id=?", self.item(item)["id"]).fetchone()[0]
    def avg(self, item):  # weighted-average cost, paise per unit
        q = self.balance(item); return D(self.value(item)) / q if q > 0 else D(0)
    def receive(self, item, qty, rate_paise, src, ref):
        qty = Q(qty); self._post(item, qty, P(qty * rate_paise), src, ref)
    def issue(self, item, qty, src, ref):
        qty = Q(qty)
        if self.balance(item) < qty: raise ShortageError(f"{item}: need {qty}, have {self.balance(item)}")
        v = P(qty * self.avg(item)); self._post(item, -qty, -v, src, ref); return v
    def stock_ledger(self, item):
        return [dict(r) for r in self._q("SELECT id,qty,value_paise,src_type,src_id,at FROM ledger WHERE item_id=? ORDER BY id", self.item(item)["id"])]
    def stock_summary(self):
        return [(r["name"], r["kind"], r["unit"], self.balance(r["name"]), rupees(self.value(r["name"])))
                for r in self._q("SELECT name,kind,unit FROM items ORDER BY kind,name")]

    # ---- purchase + production
    def purchase(self, item, qty, rate_paise, user="production"):
        pid = self._q("INSERT INTO purchases(item_id,qty,rate_paise) VALUES(?,?,?)", self.item(item)["id"], str(Q(qty)), rate_paise).lastrowid
        self.receive(item, qty, rate_paise, "PURCHASE", pid); self._audit(user, "purchase", pid); return pid

    def run_production(self, product, issued, good, damaged=0, batches=1, user="production"):
        p = self.item(product); expected = Q(p["batch_yield"]) * batches
        self.db.commit()
        with self.db:  # atomic: all stock moves or none
            run = self._q("INSERT INTO runs(product_id,batches,expected,good,damaged,material_paise) VALUES(?,?,?,?,?,0)",
                          p["id"], batches, str(expected), str(Q(good)), str(Q(damaged))).lastrowid
            cost = sum(self.issue(n, q, "RUN", run) for n, q in issued.items())
            self._q("UPDATE runs SET material_paise=? WHERE id=?", cost, run)
            self._post(product, Q(good), cost, "RUN", run)          # finished goods up, valued at material cost
            for r in self._q("SELECT i.name,b.item_id,b.qty FROM bom b JOIN items i ON i.id=b.item_id WHERE b.product_id=?", p["id"]).fetchall():
                self._line(run, r["item_id"], Q(r["qty"]) * batches, Q(issued.get(r["name"], 0)))
            self._line(run, p["id"], expected, Q(good))              # yield variance
            self._audit(user, "run", run)
        return run
    def _line(self, run, item_id, planned, actual):
        v = ((actual - planned) / planned * 100).quantize(D("0.01"))
        self._q("INSERT INTO run_lines VALUES(?,?,?,?,?,?)", run, item_id, str(planned), str(actual), str(v), int(abs(v) > TOLERANCE))
    def run_report(self, run):
        return [dict(r) for r in self._q("SELECT i.name,l.planned,l.actual,l.var_pct,l.flagged FROM run_lines l JOIN items i ON i.id=l.item_id WHERE run_id=?", run)]
    def add_overheads(self, run, labour, power, user="production"):
        r = self._q("SELECT * FROM runs WHERE id=?", run).fetchone()
        self._q("UPDATE runs SET labour_paise=?,power_paise=? WHERE id=?", labour, power, run)
        self._post(self._q("SELECT name FROM items WHERE id=?", r["product_id"]).fetchone()[0], 0, labour + power, "RUN_OVERHEAD", run)
        self._audit(user, "overheads", run)
    def cost_per_packet(self, run):
        """Weighted-average materials + overheads assigned directly to the run, spread over good packets."""
        r = self._q("SELECT * FROM runs WHERE id=?", run).fetchone()
        total = r["material_paise"] + r["labour_paise"] + r["power_paise"]
        pp = D(total) / Q(r["good"]); price = self._q("SELECT price_paise FROM items WHERE id=?", r["product_id"]).fetchone()[0]
        return {"materials": rupees(r["material_paise"]), "overheads": rupees(r["labour_paise"] + r["power_paise"]),
                "total": rupees(total), "per_packet": (pp / 100).quantize(D("0.01")),
                "margin": rupees(price - pp), "margin_pct": ((price - pp) / price * 100).quantize(D("0.1"))}

    # ---- sales
    def place_order(self, customer, salesman, lines, client_id=None):
        if client_id:  # idempotent: offline retries never duplicate
            r = self._q("SELECT id FROM orders WHERE client_id=?", client_id).fetchone()
            if r: return r["id"]
        c = self._q("SELECT id FROM customers WHERE name=?", customer).fetchone()
        oid = self._q("INSERT INTO orders(client_id,customer_id,salesman,status) VALUES(?,?,?,'SUBMITTED')", client_id, c["id"], salesman).lastrowid
        for n, q in lines.items():
            it = self.item(n); self._q("INSERT INTO order_lines VALUES(?,?,?,?)", oid, it["id"], str(Q(q)), it["price_paise"])
        return oid
    def _lines(self, oid):
        return self._q("SELECT i.name,l.qty,l.price_paise FROM order_lines l JOIN items i ON i.id=l.item_id WHERE order_id=?", oid).fetchall()
    def shortages(self, oid):
        return {r["name"]: Q(r["qty"]) - self.balance(r["name"]) for r in self._lines(oid) if self.balance(r["name"]) < Q(r["qty"])}
    def suggest_batches(self, product, shortfall): return math.ceil(shortfall / Q(self.item(product)["batch_yield"]))
    def approve(self, oid, user="admin"):
        short = self.shortages(oid); st = "ON_HOLD_SHORTAGE" if short else "APPROVED"
        self._q("UPDATE orders SET status=? WHERE id=?", st, oid); self._audit(user, "approve:" + st, oid); return st, short
    @staticmethod
    def tax(state, taxable):
        if state == FACTORY_STATE: h = P(D(taxable) * GST_RATE / 200); return h, h, 0
        return 0, 0, P(D(taxable) * GST_RATE / 100)
    def invoice(self, oid, on=None, user="admin"):
        o = self._q("SELECT * FROM orders WHERE id=?", oid).fetchone()
        if o["status"] != "APPROVED": raise ValueError("order not approved")
        on = on or date.today(); c = self._q("SELECT * FROM customers WHERE id=?", o["customer_id"]).fetchone()
        taxable = sum(P(Q(l["qty"]) * l["price_paise"]) for l in self._lines(oid))
        cg, sg, ig = self.tax(c["state"], taxable); fy = fin_year(on)
        n = self._q("SELECT COUNT(*) FROM invoices WHERE no LIKE ?", fy + "/%").fetchone()[0] + 1
        iid = self._q("INSERT INTO invoices(no,order_id,customer_id,on_date,taxable,cgst,sgst,igst,total,status) VALUES(?,?,?,?,?,?,?,?,?,'ISSUED')",
                      f"{fy}/{n:04d}", oid, c["id"], on.isoformat(), taxable, cg, sg, ig, taxable + cg + sg + ig).lastrowid
        self._q("UPDATE orders SET status='INVOICED' WHERE id=?", oid); self._audit(user, "invoice", iid); return iid
    def dispatch(self, iid, user="admin"):
        inv = self._q("SELECT * FROM invoices WHERE id=?", iid).fetchone()
        self.db.commit()
        with self.db:
            for l in self._lines(inv["order_id"]): self.issue(l["name"], l["qty"], "INVOICE", iid)
            self._q("UPDATE orders SET status='DISPATCHED' WHERE id=?", inv["order_id"]); self._audit(user, "dispatch", iid)
    def pay(self, iid, amount, user="admin"):
        self._q("INSERT INTO payments(invoice_id,amount) VALUES(?,?)", iid, amount); self._audit(user, "payment", iid)
    def outstanding(self, customer):
        cid = self._q("SELECT id FROM customers WHERE name=?", customer).fetchone()["id"]
        billed = self._q("SELECT COALESCE(SUM(total),0) FROM invoices WHERE customer_id=? AND status='ISSUED'", cid).fetchone()[0]
        paid = self._q("SELECT COALESCE(SUM(amount),0) FROM payments p JOIN invoices i ON i.id=p.invoice_id WHERE i.customer_id=?", cid).fetchone()[0]
        return billed - paid

    # ---- listings for the web layer
    def products(self):
        return [dict(r, price=rupees(r["price_paise"])) for r in self._q("SELECT id,name,unit,price_paise FROM items WHERE kind='FG' ORDER BY name")]
    def customers(self): return [r["name"] for r in self._q("SELECT name FROM customers ORDER BY name")]
    def list_orders(self, salesman=None):
        sql = "SELECT o.id,o.status,o.salesman,c.name customer FROM orders o JOIN customers c ON c.id=o.customer_id"
        rows = self._q(sql + (" WHERE o.salesman=?" if salesman else "") + " ORDER BY o.id DESC", *([salesman] if salesman else []))
        out = []
        for r in rows:
            d = dict(r); d["lines"] = [(l["name"], Q(l["qty"])) for l in self._lines(d["id"])]
            d["shortages"] = self.shortages(d["id"]) if d["status"] in ("SUBMITTED", "ON_HOLD_SHORTAGE") else {}
            out.append(d)
        return out

    # ---- reports
    def sales_register(self):
        return [dict(r) for r in self._q("SELECT i.no,i.on_date,c.name customer,c.state,i.taxable,i.cgst,i.sgst,i.igst,i.total FROM invoices i JOIN customers c ON c.id=i.customer_id ORDER BY i.id")]
    @staticmethod
    def to_csv(rows):
        out = io.StringIO()
        if rows: w = csv.DictWriter(out, rows[0].keys()); w.writeheader(); w.writerows(rows)
        return out.getvalue()

def seed(f):
    """Section 5 master data and opening stock."""
    for n, k, u, rate, op in [("Flour", "RAW", "kg", 4200, 100), ("Cooking oil", "RAW", "l", 14000, 30),
                              ("Spice mix", "RAW", "kg", 20000, 5), ("200 g pouch", "PACK", "piece", 250, 500),
                              ("Carton", "PACK", "piece", 1500, 30)]:
        f.add_item(n, k, u); f.receive(n, op, rate, "OPENING", 0)
    f.add_item("Murukku 200 g", "FG", "packet", price=5000, hsn="21069099", batch_yield=200)
    f.receive("Murukku 200 g", 50, 3000, "OPENING", 0)  # assumption: opening FG valued at Rs 30/packet
    f.set_bom("Murukku 200 g", {"Flour": 40, "Cooking oil": 10, "Spice mix": "1.2", "200 g pouch": 200, "Carton": 10})
    f.add_customer("Retailer A", "Tamil Nadu", "33AAAAA0000A1Z5"); f.add_customer("Distributor B", "Karnataka", "29BBBBB0000B1Z5", "DISTRIBUTOR")
    f.db.commit()
