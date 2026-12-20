from django.urls import path

from . import views

app_name = "consumption"

# Consumption URLs (Adem): dashboard, meters, readings and CSV import, tariffs, bills.
urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("meters/", views.meter_list, name="meter_list"),
    path("meters/new/", views.meter_create, name="meter_create"),
    path("meters/<int:pk>/", views.meter_detail, name="meter_detail"),
    path("meters/<int:pk>/edit/", views.meter_update, name="meter_update"),
    path("readings/new/", views.reading_create, name="reading_create"),
    path("meters/<int:pk>/import/", views.meter_import, name="meter_import"),
    path("tariffs/", views.tariff_list, name="tariff_list"),
    path("tariffs/new/", views.tariff_create, name="tariff_create"),
    path("bills/", views.bill_list, name="bill_list"),
    path("bills/new/", views.bill_create, name="bill_create"),
]
