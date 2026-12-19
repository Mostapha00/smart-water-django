from datetime import datetime, time

from django import forms
from django.utils import timezone

from config.forms import PlausibleDatesMixin

from .models import MeterReading, TariffBand, WaterBill, WaterMeter

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
DATETIME = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class WaterMeterForm(PlausibleDatesMixin, forms.ModelForm):
    class Meta:
        model = WaterMeter
        fields = ("zone", "serial_number", "customer_category", "installed_on", "active", "horizon_days")
        widgets = {"installed_on": DATE}
        labels = {"zone": "Zone", "serial_number": "Serial number", "customer_category": "Customer category",
                  "installed_on": "Installed on", "active": "Active", "horizon_days": "Forecast horizon (days)"}


class MeterReadingForm(PlausibleDatesMixin, forms.ModelForm):
    class Meta:
        model = MeterReading
        fields = ("meter", "recorded_at", "index_m3", "source")
        widgets = {"recorded_at": DATETIME}
        labels = {"meter": "Meter", "recorded_at": "Reading date", "index_m3": "Cumulative index (m³)", "source": "Source"}
        help_texts = {"index_m3": "The value shown on the meter (cumulative), not the consumption of the period."}


class TariffBandForm(PlausibleDatesMixin, forms.ModelForm):
    class Meta:
        model = TariffBand
        fields = "__all__"
        widgets = {"valid_from": DATE, "valid_until": DATE}
        labels = {"service": "Service", "customer_category": "Customer category", "valid_from": "Valid from",
                  "valid_until": "Valid until", "lower_bound_m3": "Band: from (m³)", "upper_bound_m3": "Band: to (m³)",
                  "price_per_m3_tnd": "Price (TND/m³)", "fixed_fee_tnd": "Fixed fee (TND)"}


class WaterBillForm(PlausibleDatesMixin, forms.ModelForm):
    class Meta:
        model = WaterBill
        fields = ("meter", "sonede_band", "onas_band", "period_start", "period_end", "volume_m3")
        widgets = {"period_start": DATE, "period_end": DATE}
        labels = {"meter": "Meter", "sonede_band": "SONEDE band", "onas_band": "ONAS band",
                  "period_start": "Period start", "period_end": "Period end", "volume_m3": "Volume (m³)"}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["volume_m3"].required = False
        self.fields["volume_m3"].help_text = "Leave empty: calculated from the meter readings over the period."

    def clean(self):
        data = super().clean()
        meter, start, end = data.get("meter"), data.get("period_start"), data.get("period_end")
        if data.get("volume_m3") is None and meter and start and end and not self.errors:
            tz = timezone.get_current_timezone()
            # Both bounds at the END of their day: the reading taken on the first day of the period is its opening
            # index, whatever its time. With the start of the day, a reading at 09:00 was missed and the previous
            # one was used: the bill silently included the month before.
            result = meter.volume_between(datetime.combine(start, time.max, tz), datetime.combine(end, time.max, tz))
            if result is None:
                self.add_error("volume_m3", "Not enough readings over this period to calculate the volume: enter it.")
            else:
                data["volume_m3"] = result[0]
                self.instance.volume_m3 = result[0]
        return data
