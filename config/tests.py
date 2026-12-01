"""Home page and menu: the four modules of the guide, a single entry for AI, the four-step scenario."""
from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase
from django.urls import reverse

PASSWORD = "x-Pass-12345"


class HomeAndMenuTests(TestCase):
    def setUp(self):
        self.reader = User.objects.create_user("reader", password=PASSWORD)
        self.staff = User.objects.create_user("staff", password=PASSWORD, is_staff=True)

    def test_home_requires_login_and_is_where_login_leads(self):
        self.assertRedirects(self.client.get("/"), f"{reverse('login')}?next=/")
        response = self.client.post(reverse("login"), {"username": "reader", "password": PASSWORD})
        self.assertRedirects(response, reverse("home"))

    def test_home_shows_the_scenario_and_the_four_modules_with_live_figures(self):
        call_command("seed_demo", verbosity=0)
        call_command("seed_tekup", verbosity=0)
        self.client.force_login(self.reader)
        response = self.client.get(reverse("home"))
        for text in ("1 · Record", "2 · Investigate", "3 · Repair", "4 · Measure",
                     "Network &amp; equipment", "Consumption &amp; billing", "Quality &amp; leaks", "Savings &amp; audits"):
            self.assertContains(response, text)
        self.assertEqual((response.context["sites"], response.context["equipment"], response.context["meters"]), (2, 26, 13))
        self.assertContains(response, "2 open incidents")
        for url in ("consumption:meter_list", "quality_leaks:incident_list", "infrastructure:work_list", "sustainability:dashboard",
                    "infrastructure:ml_dashboard"):
            self.assertContains(response, reverse(url))

    def test_menu_has_the_four_modules_one_ai_entry_and_admin_pages_for_staff_only(self):
        self.client.force_login(self.reader)
        html = self.client.get(reverse("home")).content.decode()
        menu = html[html.index('<nav class="aq-nav">'):html.index("</nav>")]
        for number, label in enumerate(("Network &amp; equipment", "Consumption", "Quality &amp; leaks", "Savings &amp; audits"), start=1):
            self.assertIn(f'<span class="aq-nav-num">{number}</span>{label}</a>', menu)
        link = 'href="{}"'.format
        self.assertEqual(menu.count(link(reverse("infrastructure:ml_dashboard"))), 1)
        self.assertNotIn(link(reverse("infrastructure:ml_overview")), menu)  # the model details are on the AI page
        self.assertNotIn(link(reverse("infrastructure:overview")), menu)
        self.client.force_login(self.staff)
        html = self.client.get(reverse("home")).content.decode()
        self.assertIn(link(reverse("infrastructure:overview")), html[html.index('<nav class="aq-nav">'):html.index("</nav>")])
