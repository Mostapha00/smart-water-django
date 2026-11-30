"""
Page d'accueil : ce que fait AquaMind, les quatre modules du projet (un par étudiant) et le scénario
« Enregistrer → Enquêter → Réparer → Mesurer » du guide, avec des liens vers chaque étape.

Volontairement légère : de simples comptages, sans charger les bibliothèques d'IA (la première page après
la connexion doit s'afficher tout de suite).
"""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render

from consumption.models import MeterReading, WaterBill, WaterMeter
from infrastructure.models import MaintenanceWork, Site, WaterPipe, WaterPump
from infrastructure.services import ml_checks
from quality_leaks.models import LeakIncident, WaterQualityTest
from sustainability.models import AuditReport, SustainabilityProject


@login_required
def home(request):
    return render(request, "home.html", {
        "sites": Site.objects.count(),
        "equipment": WaterPipe.objects.count() + WaterPump.objects.count(),
        "open_works": MaintenanceWork.objects.filter(completed_at__isnull=True).count(),
        "meters": WaterMeter.objects.count(),
        "readings": MeterReading.objects.count(),
        "bills": WaterBill.objects.count(),
        "open_incidents": LeakIncident.objects.filter(status="investigation").count(),
        "quality_tests": WaterQualityTest.objects.count(),
        "projects": SustainabilityProject.objects.filter(status__in=["proposed", "approved", "in_progress"]).count(),
        "audits": AuditReport.objects.count(),
        "check": ml_checks.last_report(),
    })
