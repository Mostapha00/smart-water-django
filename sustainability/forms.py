from django import forms

from config.forms import PlausibleDatesMixin

from .models import ConservationTarget, MeasuredBenefit, OptimizationRun, SustainabilityProject

DATE = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class StyledModelForm(PlausibleDatesMixin, forms.ModelForm):
    pass  # les classes Bootstrap sont ajoutées au rendu (templates/aquamind/_fields.html)


class ConservationTargetForm(StyledModelForm):
    class Meta:
        model = ConservationTarget
        fields = "__all__"
        widgets = {"period_start": DATE, "period_end": DATE, "notes": forms.Textarea(attrs={"rows": 3})}
        labels = {"site": "Site", "name": "Name", "period_start": "Start", "period_end": "End",
                  "baseline_m3": "Baseline consumption (m³)", "target_reduction_percent": "Target reduction (%)",
                  "department": "Department", "notes": "Notes"}

    def clean(self):
        data = super().clean()
        if data.get("period_start") and data.get("period_end") and data["period_end"] < data["period_start"]:
            self.add_error("period_end", "The end must be after the start.")
        return data


class SustainabilityProjectForm(StyledModelForm):
    class Meta:
        model = SustainabilityProject
        fields = "__all__"
        widgets = {"start_date": DATE, "completion_date": DATE, "description": forms.Textarea(attrs={"rows": 3})}
        labels = {"site": "Site", "name": "Name", "project_type": "Project type", "description": "Description",
                  "budget_tnd": "Budget (TND)", "expected_savings_m3": "Expected savings (m³/year)",
                  "expected_annual_savings_tnd": "Expected savings (TND/year)", "start_date": "Start",
                  "completion_date": "End", "status": "Status"}


class MeasuredBenefitForm(StyledModelForm):
    class Meta:
        model = MeasuredBenefit
        fields = "__all__"
        widgets = {"period_start": DATE, "period_end": DATE, "evidence": forms.Textarea(attrs={"rows": 3})}
        labels = {"project": "Project", "period_start": "Start", "period_end": "End",
                  "measured_savings_m3": "Measured savings (m³)", "measured_savings_tnd": "Measured savings (TND)",
                  "verified": "Verified", "evidence": "Evidence (readings, bills)"}

    def clean(self):
        data = super().clean()
        if data.get("period_start") and data.get("period_end") and data["period_end"] < data["period_start"]:
            self.add_error("period_end", "The end must be after the start.")
        return data


class OptimizationRunForm(StyledModelForm):
    class Meta:
        model = OptimizationRun
        fields = ("site", "budget_tnd", "objective")
        labels = {"site": "Site (empty = all sites)", "budget_tnd": "Available budget (TND)", "objective": "Objective"}
        help_texts = {"objective": "Proposed, approved and in-progress projects are compared; PuLP chooses the best combination."}
