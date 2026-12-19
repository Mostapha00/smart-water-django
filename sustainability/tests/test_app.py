from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.test import TestCase
from django.urls import reverse

from infrastructure.models import Site, WaterZone
from sustainability.models import ConservationTarget, SustainabilityProject
from sustainability.services.optimization import optimize_projects


class SustainabilityTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username="manager", password="safe-pass-123")
        # Generating an audit report is a write action: the manager needs this permission.
        self.user.user_permissions.add(Permission.objects.get(content_type__app_label="sustainability", codename="add_auditreport"))
        self.site = Site.objects.create(code="SUS-01", name="Demo", governorate="Tunis")
        WaterZone.objects.create(site=self.site, code="Z1", name="Atelier")
        self.client.force_login(self.user)

    def test_target_calculates_reduced_volume(self):
        target = ConservationTarget.objects.create(
            site=self.site, name="2026", period_start="2026-01-01", period_end="2026-12-31",
            baseline_m3=1000, target_reduction_percent=15,
        )
        self.assertEqual(target.target_m3, Decimal("850.000"))

    def test_greedy_optimizer_respects_budget(self):
        SustainabilityProject.objects.create(site=self.site, name="A", budget_tnd=100, expected_savings_m3=50)
        SustainabilityProject.objects.create(site=self.site, name="B", budget_tnd=200, expected_savings_m3=200)
        result = optimize_projects(SustainabilityProject.objects.all(), 200)
        self.assertLessEqual(result["total_cost"], Decimal("200"))
        self.assertEqual(result["projects"][0].name, "B")

    def test_authenticated_dashboard_and_audit_pdf(self):
        self.assertEqual(self.client.get(reverse("sustainability:dashboard")).status_code, 200)
        response = self.client.post(reverse("sustainability:audit_report"), {})
        self.assertEqual(response.status_code, 302)
        pdf = self.client.get(response.url)
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_audit_form_refuses_impossible_periods(self):
        url = reverse("sustainability:audit_report")
        for data, message in (({"period_start": "0001-01-01", "period_end": "2026-01-31"}, "Enter dates between"),
                              ({"period_start": "2026-01-01", "period_end": "9999-12-31"}, "Enter dates between"),
                              ({"period_start": "2026-02-01", "period_end": "2026-01-01"}, "must be after its start"),
                              ({"period_start": "abc", "period_end": "2026-01-01"}, "Invalid dates")):
            with self.subTest(data=data):
                self.assertContains(self.client.post(url, data), message)

    def test_target_form_refuses_impossible_dates(self):
        self.user.user_permissions.add(Permission.objects.get(content_type__app_label="sustainability", codename="add_conservationtarget"))
        data = {"site": self.site.pk, "name": "2026", "period_start": "2026-01-01", "period_end": "2026-12-31",
                "baseline_m3": "1000", "target_reduction_percent": "15"}
        response = self.client.post(reverse("sustainability:target_create"), {**data, "period_start": "0001-01-01"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("period_start", response.context["form"].errors)
        self.assertEqual(self.client.post(reverse("sustainability:target_create"), data).status_code, 302)
        target = ConservationTarget.objects.get()
        self.assertEqual(self.client.get(target.get_absolute_url()).status_code, 200)
