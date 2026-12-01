from django.urls import path

from . import views

app_name = "infrastructure"

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    # Administration et IA
    path("overview/", views.overview, name="overview"),
    path("overview/equipment.csv", views.overview_csv, name="overview_csv"),
    path("ai/", views.ml_overview, name="ml_overview"),
    path("ai/dashboard/", views.ml_dashboard, name="ml_dashboard"),
    path("ai/train/", views.ml_train, name="ml_train"),
    path("ai/check/", views.ml_check, name="ml_check"),
    # Sites
    path("sites/", views.SiteListView.as_view(), name="site_list"),
    path("sites/new/", views.SiteCreateView.as_view(), name="site_create"),
    path("sites/<int:pk>/", views.SiteDetailView.as_view(), name="site_detail"),
    path("sites/<int:pk>/edit/", views.SiteUpdateView.as_view(), name="site_update"),
    path("sites/<int:pk>/delete/", views.SiteDeleteView.as_view(), name="site_delete"),
    path("sites/<int:pk>/3d/", views.site_maquette, name="site_maquette"),
    path("sites/<int:pk>/3d.json", views.site_maquette_json, name="site_maquette_json"),
    # Zones
    path("zones/new/", views.ZoneCreateView.as_view(), name="zone_create"),
    path("zones/<int:pk>/edit/", views.ZoneUpdateView.as_view(), name="zone_update"),
    path("zones/<int:pk>/delete/", views.ZoneDeleteView.as_view(), name="zone_delete"),
    path("zones/<int:pk>/position/", views.zone_position, name="zone_position"),
    # Canalisations
    path("pipes/new/", views.PipeCreateView.as_view(), name="pipe_create"),
    path("pipes/<int:pk>/", views.PipeDetailView.as_view(), name="pipe_detail"),
    path("pipes/<int:pk>/edit/", views.PipeUpdateView.as_view(), name="pipe_update"),
    path("pipes/<int:pk>/delete/", views.PipeDeleteView.as_view(), name="pipe_delete"),
    # Pompes
    path("pumps/new/", views.PumpCreateView.as_view(), name="pump_create"),
    path("pumps/<int:pk>/", views.PumpDetailView.as_view(), name="pump_detail"),
    path("pumps/<int:pk>/edit/", views.PumpUpdateView.as_view(), name="pump_update"),
    path("pumps/<int:pk>/delete/", views.PumpDeleteView.as_view(), name="pump_delete"),
    # Prédiction IA
    path("equipment/<str:kind>/<int:pk>/predict/", views.equipment_predict, name="equipment_predict"),
    # Maintenance
    path("work-orders/", views.WorkListView.as_view(), name="work_list"),
    path("work-orders/new/", views.WorkCreateView.as_view(), name="work_create"),
    path("work-orders/<int:pk>/", views.WorkDetailView.as_view(), name="work_detail"),
    path("work-orders/<int:pk>/edit/", views.WorkUpdateView.as_view(), name="work_update"),
    path("work-orders/<int:pk>/close/", views.work_close, name="work_close"),
]
