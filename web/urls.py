from django.urls import path
from . import views as v
urlpatterns = [path("", v.home), path("order/new/", v.order_new), path("my-orders/", v.my_orders),
               path("orders/", v.orders_admin), path("orders/<int:oid>/<str:action>/", v.order_action), path("stock/", v.stock)]
