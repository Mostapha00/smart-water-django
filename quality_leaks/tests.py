from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from infrastructure.models import Site, WaterPipe, WaterPump, WaterZone

from .models import AlertRule, LeakIncident, WaterQualityTest


class QualityLeaksTests(TestCase):
    def setUp(self):
        self.site = Site.objects.create(code="S1", name="Site 1", governorate="Tunis")
        self.zone = WaterZone.objects.create(site=self.site, code="Z1", name="Zone 1")

    def test_classification_and_rule_evaluation(self):
        test = WaterQualityTest.objects.create(
            zone=self.zone, ph=Decimal("9.0"), turbidity_ntu=Decimal("2")
        )
        rule = AlertRule.objects.create(
            name="pH élevé", parameter="ph", operator="gt", threshold=Decimal("8.5")
        )
        self.assertEqual(test.classify_potability(), Decimal("0.5"))
        self.assertEqual(test.evaluate_rules(), [rule])

    def test_incident_target_is_xor(self):
        pipe = WaterPipe.objects.create(
            zone=self.zone, reference="P1", material="PVC", length_m=10, diameter_mm=50
        )
        pump = WaterPump.objects.create(
            zone=self.zone, reference="M1", power_kw=2, rated_flow_m3_h=10
        )
        incident = LeakIncident(suspected_pipe=pipe, suspected_pump=pump)
        with self.assertRaises(ValidationError):
            incident.full_clean()

    def test_water_test_form_refuses_impossible_dates(self):
        from django.contrib.auth.models import User
        from django.urls import reverse

        self.client.force_login(User.objects.create_superuser("admin", "a@example.tn", "x-Pass-12345"))
        url = reverse("quality_leaks:test_create")
        data = {"zone": self.zone.pk, "sampled_at": "2026-10-22T09:00", "ph": "7.2"}
        for bad in ("0001-01-01T00:00", "9999-12-31T23:59", "", "abc"):
            with self.subTest(sampled_at=bad):
                response = self.client.post(url, {**data, "sampled_at": bad})
                self.assertEqual(response.status_code, 200)
                self.assertIn("sampled_at", response.context["form"].errors)
        self.assertEqual(WaterQualityTest.objects.count(), 0)
        self.assertRedirects(self.client.post(url, data), reverse("quality_leaks:test_list"))

    def test_incident_form_gives_one_clear_message_for_pipe_and_pump(self):
        from django.contrib.auth.models import User
        from django.urls import reverse

        from consumption.models import WaterMeter

        self.client.force_login(User.objects.create_superuser("admin", "a@example.tn", "x-Pass-12345"))
        meter = WaterMeter.objects.create(zone=self.zone, serial_number="M-1")
        pipe = WaterPipe.objects.create(zone=self.zone, reference="P1", material="PVC", length_m=10, diameter_mm=50)
        pump = WaterPump.objects.create(zone=self.zone, reference="M1", power_kw=2, rated_flow_m3_h=10)
        data = {"meter": meter.pk, "suspected_pipe": pipe.pk, "suspected_pump": pump.pk, "position_on_pipe": "0.5"}
        response = self.client.post(reverse("quality_leaks:incident_create"), data)
        form = response.context["form"]
        self.assertEqual(set(form.errors), {"suspected_pipe", "suspected_pump"})
        self.assertContains(response, "Choose a suspected pipe OR a suspected pump, not both.", count=2)
        self.assertNotContains(response, "Constraint")
        # Same mistake while editing an incident that already has a pump.
        incident = LeakIncident.objects.create(meter=meter, suspected_pump=pump)
        response = self.client.post(reverse("quality_leaks:incident_update", args=[incident.pk]), data)
        self.assertEqual(set(response.context["form"].errors), {"suspected_pipe", "suspected_pump"})
        self.assertNotContains(response, "Constraint")
        del data["suspected_pump"]
        self.assertRedirects(self.client.post(reverse("quality_leaks:incident_update", args=[incident.pk]), data),
                             incident.get_absolute_url())
        incident.refresh_from_db()
        self.assertEqual((incident.suspected_pipe, incident.suspected_pump), (pipe, None))
