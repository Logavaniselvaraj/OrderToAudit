from django.conf import settings
from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand
from oas import Factory, seed

class Command(BaseCommand):
    help = "Create demo users (password demo123) and load section 5 data through benchmark step 3"
    def handle(self, *a, **o):
        for role, names in {"salesman": ["salesman_a", "salesman_b"], "admin": ["admin"], "production": ["production"]}.items():
            g, _ = Group.objects.get_or_create(name=role)
            for n in names:
                u, new = User.objects.get_or_create(username=n)
                if new: u.set_password("demo123"); u.save()
                u.groups.add(g)
        f = Factory(settings.FACTORY_DB)
        if not f._q("SELECT 1 FROM items").fetchone():
            seed(f); f.purchase("Flour", 60, 4500)
            f.run_production("Murukku 200 g", {"Flour": 40, "Cooking oil": "10.5", "Spice mix": "1.2", "200 g pouch": 194, "Carton": 9}, good=188, damaged=6)
            f.db.commit()
        self.stdout.write("Demo ready. Logins: salesman_a, salesman_b, admin, production (password demo123)")
