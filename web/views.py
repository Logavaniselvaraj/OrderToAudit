from decimal import Decimal, InvalidOperation
from functools import wraps
from uuid import uuid4
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST
from oas import Factory, ShortageError

def fac(): return Factory(settings.FACTORY_DB)

def role_required(*roles):
    def deco(view):
        @login_required
        @wraps(view)
        def inner(request, *a, **kw):
            if not request.user.groups.filter(name__in=roles).exists():
                return HttpResponseForbidden("Not allowed for your role")
            return view(request, *a, **kw)
        return inner
    return deco

@login_required
def home(request):
    names = set(request.user.groups.values_list("name", flat=True))
    return redirect("/order/new/" if "salesman" in names else "/orders/" if "admin" in names else "/stock/")

@role_required("salesman")
def order_new(request):
    f = fac()
    if request.method == "POST":
        lines = {}
        for p in f.products():
            try:
                q = Decimal(request.POST.get(f"q_{p['id']}", "0") or "0")
            except InvalidOperation:
                q = Decimal(0)
            if q > 0: lines[p["name"]] = q
        if not request.POST.get("customer") or not lines:
            messages.error(request, "Pick a customer and enter at least one quantity.")
        else:
            f.place_order(request.POST["customer"], request.user.username, lines, client_id=request.POST.get("client_id") or None)
            f.db.commit(); messages.success(request, "Order submitted to the factory.")
            return redirect("/my-orders/")
    return render(request, "order_new.html", {"products": f.products(), "customers": f.customers(), "client_id": uuid4()})

@role_required("salesman")
def my_orders(request):
    return render(request, "my_orders.html", {"orders": fac().list_orders(salesman=request.user.username)})

@role_required("admin")
def orders_admin(request):
    return render(request, "orders_admin.html", {"orders": fac().list_orders()})

@role_required("admin")
@require_POST
def order_action(request, oid, action):
    f, who = fac(), request.user.username
    try:
        if action == "approve":
            status, short = f.approve(oid, who)
            if short: messages.error(request, "Order #%d on hold: short by %s. Produce more or reduce the quantity." % (oid, ", ".join(f"{q} {n}" for n, q in short.items())))
            else: messages.success(request, f"Order #{oid} approved. Stock covers it.")
        elif action == "invoice":
            iid = f.invoice(oid, user=who); f.dispatch(iid, user=who); messages.success(request, f"Order #{oid} invoiced and dispatched.")
        f.db.commit()
    except (ValueError, ShortageError) as e:
        f.db.rollback(); messages.error(request, str(e))
    return redirect("/orders/")

@role_required("admin", "production")
def stock(request):
    return render(request, "stock.html", {"rows": fac().stock_summary()})
