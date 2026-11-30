"""
Page Intelligence artificielle (état des modèles, bouton d'entraînement) et vue d'ensemble administrateur.

- La page IA est lisible par tout utilisateur connecté ; seul un superutilisateur peut entraîner.
- La vue d'ensemble et son export CSV sont réservés aux administrateurs (is_staff).
"""
import csv
import importlib.util
import io
import tempfile
from datetime import date, datetime
from decimal import Decimal
from io import StringIO
from unittest import skipUnless

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from consumption.models import MeterReading, WaterMeter
from infrastructure.models import MaintenanceWork, WaterPipe
from infrastructure.services import ml_pipeline
from infrastructure.services.artifacts import artifact_path

from .factories import make_pipe, make_pump, make_site, make_tech, make_zone

HAS_SKLEARN = bool(importlib.util.find_spec("sklearn"))
PASSWORD = "x-Pass-12345"


class IsolatedMLDir(TestCase):
    """Chaque test a son propre dossier de modèles : rien ne fuit vers les autres tests."""

    def setUp(self):
        super().setUp()
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix="aquamind-ml-page-"))
        self.enterContext(override_settings(AQUAMIND_ML_DIR=directory, AQUAMIND_FAILURE_MODEL_PATH=""))
        self.admin = User.objects.create_superuser("admin", "admin@example.tn", PASSWORD)
        self.reader = User.objects.create_user("reader", password=PASSWORD)
        self.staff = User.objects.create_user("staff", password=PASSWORD, is_staff=True)


class MLPageTests(IsolatedMLDir):
    url = reverse("infrastructure:ml_overview")
    train_url = reverse("infrastructure:ml_train")

    def test_every_user_sees_the_models_but_cannot_train(self):
        self.client.force_login(self.reader)
        response = self.client.get(self.url)
        self.assertContains(response, "Détail et vérification des modèles")
        for title in ("Risque de panne à 30 jours", "Détection de fuites", "Prévision de consommation",
                      "Choix des projets sous budget", "Potabilité de l&#x27;eau"):
            self.assertContains(response, title)
        self.assertContains(response, "Aucun entraînement enregistré")
        self.assertNotContains(response, self.train_url)
        self.assertNotContains(response, "Recalculer sans réentraîner")  # retiré : l'entraînement recalcule déjà tout
        dashboard = reverse("infrastructure:ml_dashboard")
        self.assertContains(self.client.get(reverse("infrastructure:dashboard")), dashboard)  # une seule entrée IA, dans le menu
        self.assertContains(self.client.get(dashboard), self.url)  # le détail est à un clic du tableau de bord IA

    def test_buttons_bring_you_back_to_the_page_you_came_from(self):
        dashboard = reverse("infrastructure:ml_dashboard")
        self.client.force_login(self.admin)
        response = self.client.post(reverse("infrastructure:ml_check"), {"next": dashboard})
        self.assertRedirects(response, dashboard, fetch_redirect_response=False)
        response = self.client.post(reverse("infrastructure:ml_check"), {"next": "https://evil.example/"})  # jamais hors du site
        self.assertRedirects(response, self.url + "#verification", fetch_redirect_response=False)

    def test_only_a_superuser_can_train(self):
        self.assertRedirects(self.client.post(self.train_url), f"{reverse('login')}?next={self.train_url}")
        for user in (self.reader, self.staff):
            self.client.force_login(user)
            self.assertEqual(self.client.post(self.train_url, {"mode": "full"}).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(self.train_url).status_code, 405)
        self.assertContains(self.client.get(self.url), self.train_url)

    def test_recalculate_without_training_uses_the_rules_and_is_reported(self):
        zone = make_zone(make_site())
        pipe = make_pipe(zone)
        self.client.force_login(self.admin)
        response = self.client.post(self.train_url, {"mode": "predict"}, follow=True)
        self.assertRedirects(response, self.url)
        self.assertContains(response, "Prédictions recalculées : 1 équipement(s)")
        self.assertFalse(artifact_path("failure_risk").exists())
        pipe.refresh_from_db()
        self.assertEqual(pipe.model_version, "baseline-0.1")
        report = ml_pipeline.last_report()
        self.assertEqual((report["by"], report["predict_only"], report["steps"]), ("admin", True, []))
        self.assertContains(response, "Recalcul seul, sans réentraînement")

    @skipUnless(HAS_SKLEARN, "requirements-ml.txt non installé")
    def test_training_from_the_page_activates_the_models_like_the_command(self):
        call_command("seed_demo", verbosity=0)
        call_command("seed_tekup", verbosity=0)  # 3 ans d'interventions simulées : plus de 30 pannes à apprendre
        self.client.force_login(self.admin)
        response = self.client.post(self.train_url, {"mode": "full"}, follow=True)
        self.assertContains(response, "Random Forest · risque de panne : Entraîné, version random-forest-")
        self.assertContains(response, "LightGBM · prévision de consommation : Entraîné, version lightgbm-")
        cards = {card["key"]: card for card in response.context["cards"]}
        self.assertEqual((cards["failure"]["state"], cards["forecast"]["state"], cards["anomaly"]["state"]),
                         ("active", "active", "active"))
        self.assertContains(response, "Test sur des mois jamais vus")
        self.assertTrue(artifact_path("failure_risk").exists())
        self.assertTrue(all(p.model_version.startswith("random-forest-") for p in WaterPipe.objects.all()))
        self.assertTrue(MeterReading.objects.filter(model_version="isolation-forest-1").exists())
        self.assertEqual(ml_pipeline.last_report()["by"], "admin")

        out = StringIO()
        call_command("train_models", stdout=out)
        self.assertIn("Terminé", out.getvalue())
        self.assertEqual(ml_pipeline.last_report()["by"], "commande train_models")

    def test_an_unreadable_report_is_ignored(self):
        artifact_path("x").parent.mkdir(parents=True, exist_ok=True)
        (artifact_path("x").parent / ml_pipeline.REPORT_FILE).write_text("{pas du json", encoding="utf-8")
        self.assertIsNone(ml_pipeline.last_report())
        self.client.force_login(self.reader)
        self.assertContains(self.client.get(self.url), "Aucun entraînement enregistré")


class AdminOverviewTests(IsolatedMLDir):
    url = reverse("infrastructure:overview")
    csv_url = reverse("infrastructure:overview_csv")

    def setUp(self):
        super().setUp()
        self.school = make_site("SIT-A", name="École A")
        self.factory = make_site("SIT-B", name="Usine B", site_type="usine")
        za, zb = make_zone(self.school, "Z-A1", name="Bloc A"), make_zone(self.factory, "Z-B1", name="Atelier B")
        self.old_pipe = make_pipe(za, "CND-A1", material="Fonte", length_m=Decimal("120.50"), installation_date=date(1995, 1, 1),
                                  status="a_surveiller", failure_risk_30d=Decimal("0.72"), model_version="baseline-0.1")
        self.pump = make_pump(zb, "PMP-B1", power_kw=Decimal("1.50"), status="en_panne", failure_risk_30d=Decimal("0.35"),
                              model_version="baseline-0.1")
        self.new_pipe = make_pipe(zb, "CND-B1", installation_date=date(2022, 1, 1))
        MaintenanceWork.objects.create(technician=make_tech(), pump=self.pump, scheduled_at=timezone.now(), maintenance_type="corrective")
        meter = WaterMeter.objects.create(zone=za, serial_number="MTR-A1")
        MeterReading.objects.create(meter=meter, recorded_at=timezone.make_aware(datetime(2026, 1, 1)), index_m3=Decimal("100"))

    def test_reserved_to_administrators(self):
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.assertEqual(self.client.get(self.csv_url).status_code, 403)
        self.assertNotContains(self.client.get(reverse("infrastructure:dashboard")), self.url)
        self.client.force_login(self.staff)
        self.assertEqual(self.client.get(self.url).status_code, 200)
        self.assertContains(self.client.get(reverse("infrastructure:dashboard")), self.url)

    def test_shows_every_site_equipment_meter_and_open_work_with_details(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.url)
        for text in ("École A", "Usine B", "CND-A1", "PMP-B1", "CND-B1", "MTR-A1", "Fonte · 120,5 m · Ø 50 mm",
                     "1,5 kW · 5 m³/h", "À surveiller", "En panne", "72 %", "1 ouverte"):
            self.assertContains(response, text)
        ctx = response.context
        self.assertEqual((ctx["totals"]["sites"], ctx["totals"]["pipes"], ctx["totals"]["pumps"], ctx["totals"]["meters"]), (2, 2, 1, 1))
        self.assertEqual((ctx["totals"]["high_risk"], ctx["totals"]["problems"], ctx["totals"]["open_works"]), (1, 2, 1))
        self.assertEqual([r["eq"].reference for r in ctx["equipment"]], ["CND-A1", "PMP-B1", "CND-B1"])  # risque décroissant
        sites = {row["site"].code: row for row in ctx["sites"]}
        self.assertEqual((sites["SIT-B"]["pipes"], sites["SIT-B"]["pumps"], sites["SIT-B"]["open_works"]), (1, 1, 1))
        self.assertEqual(sites["SIT-A"]["meters"], 1)
        self.assertEqual(ctx["totals"]["replacement_value"],
                         sum(e.estimate_replacement_cost() for e in (self.old_pipe, self.pump, self.new_pipe)))

    def test_filters_and_sorting(self):
        self.client.force_login(self.admin)

        def refs(query):
            return [r["eq"].reference for r in self.client.get(self.url, query).context["equipment"]]

        self.assertEqual(refs({"type": "pump"}), ["PMP-B1"])
        self.assertEqual(refs({"site": self.factory.pk}), ["PMP-B1", "CND-B1"])
        self.assertEqual(refs({"risque": "eleve"}), ["CND-A1"])
        self.assertEqual(refs({"risque": "non_calcule"}), ["CND-B1"])
        self.assertEqual(refs({"statut": "en_panne"}), ["PMP-B1"])
        self.assertEqual(refs({"q": "fonte"}), ["CND-A1"])
        self.assertEqual(refs({"q": "atelier"}), ["PMP-B1", "CND-B1"])
        self.assertEqual(refs({"tri": "age"}), ["CND-A1", "PMP-B1", "CND-B1"])
        self.assertEqual(refs({"tri": "reference"}), ["CND-A1", "CND-B1", "PMP-B1"])
        self.assertEqual(refs({"site": "x", "type": "?", "statut": "zz", "risque": "1", "tri": "drop"}), ["CND-A1", "PMP-B1", "CND-B1"])

    def test_csv_export_uses_the_same_filters(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.csv_url, {"site": self.factory.pk})
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertIn("attachment;", response["Content-Disposition"])
        text = response.content.decode("utf-8")
        self.assertTrue(text.startswith("﻿"))
        rows = list(csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=";"))
        self.assertEqual(rows[0][0], "Référence")
        self.assertEqual([r[0] for r in rows[1:]], ["PMP-B1", "CND-B1"])
        self.assertEqual(rows[1][7:9], ["En panne", "35"])
