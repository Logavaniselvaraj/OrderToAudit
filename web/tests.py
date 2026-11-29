import os, tempfile
from django.core.management import call_command
from django.test import Client, TestCase, override_settings
from .views import fac

class WebFlow(TestCase):
    def setUp(self):
        self.ov = override_settings(FACTORY_DB=os.path.join(tempfile.mkdtemp(), "f.db")); self.ov.enable()
        call_command("setup_demo", verbosity=0)
    def tearDown(self): self.ov.disable()
    def login(self, user):
        c = Client(); self.assertTrue(c.login(username=user, password="demo123")); return c
    def test_order_to_dispatch_and_role_isolation(self):
        s, a = self.login("salesman_a"), self.login("admin")
        self.assertEqual(s.get("/orders/").status_code, 403)          # salesman cannot see admin screen
        self.assertEqual(a.get("/order/new/").status_code, 403)       # admin cannot place orders
        pid = fac().item("Murukku 200 g")["id"]
        data = {"customer": "Retailer A", "client_id": "u1", f"q_{pid}": "150"}
        s.post("/order/new/", data); s.post("/order/new/", data)       # double submit = one order
        self.assertEqual(len(fac().list_orders()), 1)
        a.post("/orders/1/approve/"); a.post("/orders/1/invoice/")
        f = fac()
        self.assertEqual(f.balance("Murukku 200 g"), 88)
        self.assertEqual(f.sales_register()[0]["total"], 787500)
    def test_shortage_holds_order(self):
        s, a = self.login("salesman_b"), self.login("admin"); pid = fac().item("Murukku 200 g")["id"]
        s.post("/order/new/", {"customer": "Distributor B", "client_id": "u2", f"q_{pid}": "300"})
        a.post("/orders/1/approve/")
        self.assertEqual(fac().list_orders()[0]["status"], "ON_HOLD_SHORTAGE")
