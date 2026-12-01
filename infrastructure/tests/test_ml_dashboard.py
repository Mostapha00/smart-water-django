"""
AI dashboard: readable by every logged-in user, and each chart gets data consistent with the models
(and with the fallback rules when the models are not trained).
"""
import importlib.util
import json
import re
import tempfile
from io import StringIO
from unittest import skipUnless

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from consumption.models import WaterMeter
from infrastructure.services import ml_dashboard

HAS_ML = bool(importlib.util.find_spec("sklearn")) and bool(importlib.util.find_spec("lightgbm"))


def chart_data(response):
    script = re.search(r'<script id="ml-dashboard-data" type="application/json">(.*?)</script>', response.content.decode(), re.S)
    return json.loads(script.group(1))


class DashboardTests(TestCase):
    url = reverse("infrastructure:ml_dashboard")

    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory(prefix="aquamind-dashboard-"))
        self.enterContext(override_settings(AQUAMIND_ML_DIR=directory, AQUAMIND_FAILURE_MODEL_PATH=""))
        ml_dashboard._sweep_cache.clear()
        self.reader = User.objects.create_user("reader", password="x-Pass-12345")

    def seed(self):
        call_command("seed_demo", verbosity=0)
        call_command("seed_tekup", verbosity=0)

    def test_login_required_and_empty_database(self):
        self.assertRedirects(self.client.get(self.url), f"{reverse('login')}?next={self.url}")
        self.client.force_login(self.reader)
        response = self.client.get(self.url)
        self.assertContains(response, "AI dashboard")
        self.assertContains(response, "No meter with readings yet")
        self.assertContains(response, "No proposed, approved or ongoing project to compare")
        data = chart_data(response)
        self.assertEqual((data["meter"], data["errors"], data["optimization"]), (None, None, None))
        self.assertContains(self.client.get(reverse("infrastructure:ml_overview")), self.url)  # button on the AI page

    def test_demo_data_without_trained_models_shows_the_rules(self):
        self.seed()
        self.client.force_login(self.reader)
        response = self.client.get(self.url)
        self.assertContains(response, "is not trained")
        self.assertContains(response, "LightGBM is not active")
        data = chart_data(response)
        self.assertEqual(sum(len(s["points"]) for s in data["risk"]["series"]), 26)  # all the equipment, by the rule
        self.assertEqual((data["risk"]["importance"], data["errors"]), ([], None))
        self.assertEqual(data["meter"]["forecast"]["tests"], [])
        self.assertFalse(data["meter"]["forecast"]["next"]["ml"])
        self.assertTrue(all(p["best"] >= p["greedy"] for p in data["optimization"]))

    @skipUnless(HAS_ML, "requirements-ml.txt not installed")
    def test_trained_models_feed_every_chart(self):
        self.seed()
        call_command("train_models", stdout=StringIO())
        self.client.force_login(self.reader)
        response = self.client.get(self.url)
        data, ctx = chart_data(response), response.context

        # Random Forest: the six variables, whose shares add up to 100%.
        self.assertEqual(len(data["risk"]["importance"]), 6)
        self.assertAlmostEqual(sum(f["value"] for f in data["risk"]["importance"]), 100, delta=0.5)
        self.assertIsNotNone(ctx["risk"]["evaluation"])

        # Isolation Forest: by default, the meter with an alert; the leak is at least 30% above the expected level.
        self.assertEqual(data["meter"]["serial"], "MTR-GHZ-06")
        flagged = [p for p in data["meter"]["periods"] if p["flag"]]
        self.assertEqual(len(flagged), 1)
        self.assertGreaterEqual(flagged[0]["rate"], 1.3 * flagged[0]["expected"])
        self.assertEqual((ctx["kpis"]["alerts"], ctx["kpis"]["investigated"]), (1, 1))
        self.assertContains(response, "incident already under investigation")

        # LightGBM: 3 test months never seen for this meter, next forecast by the model, errors by meter.
        self.assertEqual(len(data["meter"]["forecast"]["tests"]), 3)
        self.assertTrue(data["meter"]["forecast"]["next"]["ml"])
        self.assertEqual(len(data["errors"]), WaterMeter.objects.count())
        self.assertGreater(ctx["errors"]["better"], len(data["errors"]) / 2)

        # PuLP: never worse than the simple ranking, and strictly better for at least one budget.
        self.assertTrue(all(p["best"] >= p["greedy"] for p in data["optimization"]))
        self.assertGreater(ctx["kpis"]["gain"]["m3"], 0)

    def test_choosing_a_meter(self):
        self.seed()
        self.client.force_login(self.reader)
        meter = WaterMeter.objects.get(serial_number="MTR-GHZ-01")
        data = chart_data(self.client.get(self.url, {"meter": meter.pk}))
        self.assertEqual(data["meter"]["serial"], "MTR-GHZ-01")
        self.assertEqual(len(data["meter"]["periods"]), meter.readings.count() - 1)
        fallback = chart_data(self.client.get(self.url, {"meter": "not-a-number"}))
        self.assertTrue(fallback["meter"]["serial"].startswith("MTR-"))
