from django import forms

from config.forms import PlausibleDatesMixin
from consumption.models import WaterMeter

from .models import AlertRule, LeakIncident, WaterQualityTest

DATETIME = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")


class WaterQualityTestForm(PlausibleDatesMixin, forms.ModelForm):
    class Meta:
        model = WaterQualityTest
        fields = ("zone", "sampled_at", "laboratory", "ph", "turbidity_ntu", "chlorine_mg_l", "conductivity_us_cm")
        widgets = {"sampled_at": DATETIME}
        labels = {"zone": "Zone", "sampled_at": "Sampled on", "laboratory": "Laboratory", "ph": "pH",
                  "turbidity_ntu": "Turbidity (NTU)", "chlorine_mg_l": "Chlorine (mg/L)", "conductivity_us_cm": "Conductivity (µS/cm)"}


class AlertRuleForm(forms.ModelForm):
    class Meta:
        model = AlertRule
        fields = "__all__"
        labels = {"name": "Name", "version_code": "Version", "parameter": "Parameter", "operator": "Operator",
                  "threshold": "Threshold", "unit": "Unit", "severity": "Severity",
                  "source_reference": "Reference (standard, source)", "active": "Active"}
        help_texts = {"severity": "\"critical\" opens an incident automatically when a test breaks the rule.",
                      "version_code": "Change the version when the threshold changes, to keep track of past incidents."}


class LeakIncidentForm(forms.ModelForm):
    """Le compteur est choisi dans une liste (le modèle le stocke en relation générique)."""

    meter = forms.ModelChoiceField(label="Meter", queryset=WaterMeter.objects.select_related("zone"), required=False)

    class Meta:
        model = LeakIncident
        fields = ("trigger_test", "rule", "technician", "suspected_pipe", "suspected_pump", "position_on_pipe", "description")
        labels = {"trigger_test": "Triggering test", "rule": "Alert rule", "technician": "Assigned technician",
                  "suspected_pipe": "Suspected pipe", "suspected_pump": "Suspected pump",
                  "position_on_pipe": "Position on the pipe (0 to 1)", "description": "Description"}
        help_texts = {"position_on_pipe": "For the 3D view: 0 = start, 0.5 = middle, 1 = end of the pipe."}

    field_order = ["meter", "trigger_test", "rule", "technician", "suspected_pipe", "suspected_pump", "position_on_pipe", "description"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if isinstance(self.instance.meter, WaterMeter):
            self.initial.setdefault("meter", self.instance.meter.pk)

    def clean(self):
        data = super().clean()
        if not data.get("meter") and not data.get("trigger_test"):
            raise forms.ValidationError("Give the source of the incident: a meter, a water test, or both.")
        if data.get("suspected_pipe") and data.get("suspected_pump"):
            # On the two fields (not a general error): Django then skips the model check and the database
            # constraint for them, which repeated the message twice, once as « Constraint "…" is violated ».
            for name in ("suspected_pipe", "suspected_pump"):
                self.add_error(name, "Choose a suspected pipe OR a suspected pump, not both.")
        return data

    def save(self, commit=True):
        self.instance.meter = self.cleaned_data.get("meter")
        return super().save(commit)
