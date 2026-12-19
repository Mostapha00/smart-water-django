from datetime import datetime, timezone as dt_timezone
from decimal import Decimal
from io import StringIO

from django.core.exceptions import ValidationError
from django.test import TestCase

from infrastructure.models import Site, WaterZone

from .models import MeterReading, TariffBand, WaterBill, WaterMeter


class ConsumptionModelTests(TestCase):
    def setUp(self):
        site = Site.objects.create(code="S1", name="Site", governorate="Tunis")
        zone = WaterZone.objects.create(site=site, code="Z1", name="Zone")
        self.meter = WaterMeter.objects.create(zone=zone, serial_number="M-1")

    def test_import_volume_forecast_and_anomaly(self):
        rows = StringIO("recorded_at,index_m3\n2026-01-01T00:00:00+00:00,100\n"
                        "2026-02-01T00:00:00+00:00,110\n2026-03-01T00:00:00+00:00,120\n"
                        "2026-04-01T00:00:00+00:00,150\n")
        imported = self.meter.import_csv_readings(rows)
        self.assertEqual(len(imported), 4)
        self.assertEqual(self.meter.forecast_consumption(), Decimal("16.475"))
        self.assertTrue(imported[-1].detect_anomaly())
        self.assertEqual(imported[-1].calculate_volume(), Decimal("30"))

    def test_cumulative_indexes_cannot_decrease(self):
        first = MeterReading.objects.create(
            meter=self.meter, recorded_at=datetime(2026, 1, 1, tzinfo=dt_timezone.utc), index_m3=10
        )
        reading = MeterReading(meter=self.meter, recorded_at=datetime(2026, 1, 2, tzinfo=dt_timezone.utc), index_m3=9)
        with self.assertRaises(ValidationError):
            reading.full_clean()
        self.assertIsNone(first.calculate_volume())

    def test_bill_uses_tariff_snapshot(self):
        band = TariffBand.objects.create(service="SONEDE", customer_category=self.meter.customer_category,
                                         valid_from="2026-01-01", lower_bound_m3=0,
                                         upper_bound_m3=100, price_per_m3_tnd="1.5", fixed_fee_tnd="2")
        bill = WaterBill.objects.create(meter=self.meter, sonede_band=band, period_start="2026-01-01",
                                        period_end="2026-01-31", volume_m3=10)
        self.assertEqual(bill.calculate_amounts(), Decimal("17.000"))
        self.assertEqual(bill.tariff_snapshot["sonede"]["price_per_m3_tnd"], "1.500")


class ConsumptionFormErrorTests(TestCase):
    """A wrong or missing value must come back as a message on the form, never as a server error.

    The form pages turn off the browser's own checks (novalidate), so every case below can be typed by a user.
    """

    def setUp(self):
        from django.contrib.auth.models import User

        site = Site.objects.create(code="S1", name="Site", governorate="Tunis")
        self.zone = WaterZone.objects.create(site=site, code="Z1", name="Zone")
        self.meter = WaterMeter.objects.create(zone=self.zone, serial_number="M-1")
        for day, index in ((1, 100), (3, 200)):
            MeterReading.objects.create(meter=self.meter, index_m3=index,
                                        recorded_at=datetime(2026, 1, day, tzinfo=dt_timezone.utc))
        self.client.force_login(User.objects.create_superuser("admin", "a@example.tn", "x-Pass-12345"))

    def assert_form_error(self, url, data, field):
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 200, f"{url} {data}")
        self.assertIn(field, response.context["form"].errors, f"{url} {data}")
        return response

    def test_reading_form_reports_missing_and_invalid_values(self):
        from django.urls import reverse

        url = reverse("consumption:reading_create")
        base = {"meter": self.meter.pk, "recorded_at": "2026-01-05T10:00", "index_m3": "250", "source": "manual"}
        for field, bad in (("recorded_at", ""), ("recorded_at", "abc"), ("recorded_at", "0001-01-01T00:00"),
                           ("recorded_at", "9999-12-31T23:59"), ("index_m3", ""), ("index_m3", "-5"),
                           ("index_m3", "abc"), ("meter", "")):
            with self.subTest(field=field, value=bad):
                self.assert_form_error(url, {**base, field: bad}, field)
        self.assertEqual(self.meter.readings.count(), 2)
        self.assertRedirects(self.client.post(url, base), reverse("consumption:meter_detail", args=[self.meter.pk]))
        self.assertEqual(self.meter.readings.count(), 3)

    def test_reading_entered_late_must_fit_between_its_neighbours(self):
        from django.urls import reverse

        url = reverse("consumption:reading_create")
        between = {"meter": self.meter.pk, "recorded_at": "2026-01-02T10:00", "source": "manual"}
        response = self.assert_form_error(url, {**between, "index_m3": "250"}, "index_m3")   # above the next one (200)
        self.assertContains(response, "shows only 200 m³")
        response = self.assert_form_error(url, {**between, "index_m3": "50"}, "index_m3")    # below the previous one (100)
        self.assertContains(response, "already shows 100 m³")
        self.assertEqual(self.client.post(url, {**between, "index_m3": "150"}).status_code, 302)
        volumes = [r.calculate_volume() for r in self.meter.readings.order_by("recorded_at")]
        self.assertEqual(volumes, [None, Decimal("50"), Decimal("50")])

    def test_reading_cannot_be_dated_in_the_future(self):
        from datetime import timedelta

        from django.utils import timezone

        reading = MeterReading(meter=self.meter, index_m3=300, recorded_at=timezone.now() + timedelta(days=30))
        with self.assertRaises(ValidationError) as caught:
            reading.full_clean()
        self.assertIn("recorded_at", caught.exception.message_dict)

    def test_tariff_bill_and_meter_forms_report_missing_values(self):
        from django.urls import reverse

        tariff = {"service": "SONEDE", "customer_category": "public", "valid_from": "2026-01-01", "valid_until": "2026-12-31",
                  "lower_bound_m3": "0", "upper_bound_m3": "20", "price_per_m3_tnd": "0.2", "fixed_fee_tnd": "0"}
        for field, bad in (("valid_from", ""), ("lower_bound_m3", ""), ("lower_bound_m3", "-1"), ("valid_from", "0001-01-01")):
            with self.subTest(form="tariff", field=field, value=bad):
                self.assert_form_error(reverse("consumption:tariff_create"), {**tariff, field: bad}, field)
        self.assert_form_error(reverse("consumption:tariff_create"), {**tariff, "upper_bound_m3": "0"}, "upper_bound_m3")

        bill = {"meter": self.meter.pk, "period_start": "2026-01-01", "period_end": "2026-01-31", "volume_m3": ""}
        for data, field in (({}, "period_start"), ({**bill, "period_start": ""}, "period_start"),
                            ({**bill, "period_end": ""}, "period_end"), ({**bill, "meter": ""}, "meter"),
                            ({**bill, "period_start": "0001-01-01"}, "period_start"),
                            ({**bill, "period_end": "2025-12-01"}, "period_end")):
            with self.subTest(form="bill", data=data):
                self.assert_form_error(reverse("consumption:bill_create"), data, field)
        self.assertEqual(self.client.post(reverse("consumption:bill_create"), bill).status_code, 302)
        self.assertEqual(WaterBill.objects.get().volume_m3, Decimal("100"))   # calculated from the readings

        meter = {"zone": self.zone.pk, "serial_number": "M-2", "customer_category": "public", "horizon_days": "30"}
        for bad in ("", "0", "100000"):
            with self.subTest(form="meter", horizon=bad):
                self.assert_form_error(reverse("consumption:meter_create"), {**meter, "horizon_days": bad}, "horizon_days")

    def test_csv_import_refuses_impossible_dates_and_indexes(self):
        for row in ("0001-01-01,300", "9999-12-31T23:59,300", "2026-02-01,1e40", "2026-02-01,-1", "2026-02-01,NaN"):
            with self.subTest(row=row):
                with self.assertRaises(ValidationError):
                    self.meter.import_csv_readings(StringIO(f"recorded_at,index_m3\n{row}\n"))
        self.assertEqual(self.meter.readings.count(), 2)
        imported = self.meter.import_csv_readings(StringIO("recorded_at,index_m3\n2026-02-01,300.123456\n"))
        self.assertEqual(imported[0].index_m3, Decimal("300.123"))

    def test_tariff_bands_and_bills_have_readable_names(self):
        """The bill form lists the tariff bands by name: « TariffBand object (1) » told the user nothing."""
        from django.urls import reverse

        band = TariffBand.objects.create(service="SONEDE", customer_category="public", valid_from="2026-01-01",
                                         lower_bound_m3=0, upper_bound_m3=20, price_per_m3_tnd="0.2")
        last = TariffBand.objects.create(service="ONAS", customer_category="public", valid_from="2026-01-01",
                                         lower_bound_m3=20, price_per_m3_tnd="1.04")
        self.assertEqual(str(TariffBand.objects.get(pk=band.pk)), "SONEDE · Public service · 0–20 m³ · 0.200 TND/m³")
        self.assertEqual(str(TariffBand.objects.get(pk=last.pk)), "ONAS · Public service · over 20 m³ · 1.040 TND/m³")
        response = self.client.get(reverse("consumption:bill_create"))
        self.assertContains(response, "SONEDE · Public service · 0–20 m³")
        self.assertNotContains(response, "object (")
        bill = WaterBill.objects.create(meter=self.meter, sonede_band=band, period_start="2026-01-01",
                                        period_end="2026-01-31", volume_m3=10)
        self.assertEqual(str(bill), "M-1 · 2026-01-01 → 2026-01-31")


class PeriodVolumeTests(TestCase):
    """Readings are taken during the day (09:00), not at midnight: the period figures must not shift by a month."""

    def setUp(self):
        from datetime import date, time

        from django.contrib.auth.models import User
        from django.utils import timezone

        self.site = Site.objects.create(code="S1", name="Site", governorate="Tunis")
        zone = WaterZone.objects.create(site=self.site, code="Z1", name="Zone")
        self.meter = WaterMeter.objects.create(zone=zone, serial_number="M-1")
        # 1 Sep: 1000, 1 Oct: 1100 (September = 100), 1 Nov: 1300 (October = 200), 1 Dec: 1600 (November = 300)
        for month, index in ((9, 1000), (10, 1100), (11, 1300), (12, 1600)):
            MeterReading.objects.create(meter=self.meter, index_m3=index, recorded_at=timezone.make_aware(
                datetime.combine(date(2026, month, 1), time(9, 0))))
        self.client.force_login(User.objects.create_superuser("admin", "a@example.tn", "x-Pass-12345"))

    def bill(self, start, end):
        from django.urls import reverse

        WaterBill.objects.all().delete()
        response = self.client.post(reverse("consumption:bill_create"), {
            "meter": self.meter.pk, "period_start": start, "period_end": end, "volume_m3": ""})
        return WaterBill.objects.get().volume_m3 if response.status_code == 302 else None

    def test_bill_starts_at_the_reading_of_its_first_day(self):
        self.assertEqual(self.bill("2026-10-01", "2026-11-01"), Decimal("200"))   # October only, not September + October
        self.assertEqual(self.bill("2026-10-01", "2026-11-30"), Decimal("200"))   # no reading after 1 Nov in the period
        self.assertEqual(self.bill("2026-10-01", "2026-12-01"), Decimal("500"))   # October + November
        self.assertEqual(self.bill("2026-09-15", "2026-11-01"), Decimal("300"))   # opening index: the reading before 15 Sep
        self.assertIsNone(self.bill("2026-10-01", "2026-10-31"))                  # one reading only: the volume must be typed
        self.assertIsNone(self.bill("2026-10-01", "2026-10-01"))

    def test_audit_and_target_measure_the_same_period(self):
        from datetime import date

        from sustainability.services.dashboard import executive_metrics

        self.assertEqual(executive_metrics(self.site, date(2026, 10, 1), date(2026, 12, 1))["consumption_m3"], 500.0)
        self.assertEqual(executive_metrics(self.site, date(2026, 10, 1), date(2026, 11, 30))["consumption_m3"], 200.0)
        self.assertEqual(executive_metrics(self.site)["consumption_m3"], 600.0)   # no period: everything recorded
