"""
État des modèles d'IA pour la page « Intelligence artificielle » : pour chaque fonction, le modèle utilisé
(ou la règle de secours), ses chiffres d'entraînement, ce qu'il a calculé et où voir ses résultats.

Chaque carte est un dictionnaire aux clés toujours présentes (le gabarit n'a pas à tester leur existence).
"""
from __future__ import annotations

import importlib.util
from datetime import datetime
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from . import ml_checks
from .artifacts import is_ml_version, load_artifact
from .ml_pipeline import last_report

PACKAGES = [
    ("sklearn", "scikit-learn", "Random Forest, Isolation Forest"),
    ("lightgbm", "LightGBM", "consumption forecast"),
    ("pulp", "PuLP", "budget optimization"),
    ("reportlab", "ReportLab", "PDF audit"),
]
STATES = {
    "active": ("AI model active", "green"),
    "demo": ("AI model · demo", "amber"),
    "rule": ("Fallback rule", ""),
    "solver": ("Solver active", "green"),
}


def packages() -> list[dict]:
    return [{"module": module, "name": name, "used_for": used_for, "installed": bool(importlib.util.find_spec(module))}
            for module, name, used_for in PACKAGES]


def _fmt(value):
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime("%d/%m/%Y at %H:%M") if timezone.is_aware(value) else value.strftime("%d/%m/%Y at %H:%M")
    return "—" if value in (None, "") else value


def _card(key, icon, title, algorithm, module, what, state, fallback, package=None, **extra) -> dict:
    label, color = STATES[state]
    extra["facts"] = [(k, _fmt(v)) for k, v in extra.get("facts", [])]
    card = {
        "key": key, "icon": icon, "title": title, "algorithm": algorithm, "module": module, "what": what,
        "state": state, "state_label": label, "state_color": color, "fallback": fallback,
        "package": package, "facts": [], "note": "", "split": [], "results_title": "", "results": [], "where": [],
    }
    card.update(extra)
    return card


def _split(versions, empty_label="Not calculated") -> list[dict]:
    """Répartition « calculé par un modèle / par une règle / pas encore calculé »."""
    ml = sum(n for v, n in versions.items() if is_ml_version(v))
    empty = versions.get("", 0)
    rule = sum(versions.values()) - ml - empty
    rows = [("AI model", ml, "green"), ("Rule", rule, ""), (empty_label, empty, "")]
    return [{"label": label, "n": n, "color": color} for label, n, color in rows if n]


def _versions(querysets) -> dict:
    out = {}
    for qs in querysets:
        for row in qs.values("model_version"):
            out[row["model_version"]] = out.get(row["model_version"], 0) + 1
    return out


def _step(report, key):
    for step in (report or {}).get("steps", []):
        if step.get("key") == key:
            return step
    return None


def failure_card(pkgs, report, user) -> dict:
    from ..models import WaterPipe, WaterPump
    from .risk import BASELINE_VERSION, load_model

    artifact = load_model()
    state = "rule"
    facts, note = [], ""
    if artifact is not None:
        m = artifact.get("metrics", {})
        state = "demo" if m.get("demo") else "active"
        top = sorted(m.get("feature_importance", {}).items(), key=lambda kv: kv[1], reverse=True)[:3]
        ev = m.get("evaluation")
        facts = [
            ("Version", artifact.get("version", "")),
            ("Trained on", artifact.get("trained_at")),
            ("Training examples", f"{m.get('samples', 0)} monthly snapshots, {m.get('positives', 0)} of them followed by a breakdown"),
            ("Test on unseen months", f"AUC {ev['auc_model']} (simple rule: {ev['auc_rule']}) over the last {ev['test_months']} "
                                      f"months, {ev['test_positives']} breakdowns; 0.5 = chance, 1 = perfect"
             if ev else "not possible: too few recent breakdowns"),
            ("Most useful variables", ", ".join(f"{k} ({v:.0%})" for k, v in top) or "—"),
        ]
        if state == "demo":
            note = "Too few recorded breakdowns for a reliable prediction: the model shows the method. It becomes reliable from 30 breakdowns."
    else:
        step = _step(report, "failure")
        note = step["message"] if step and not step["ok"] else "Not trained yet."

    equipment = sorted(
        [e for qs in (WaterPipe.objects.select_related("zone__site"), WaterPump.objects.select_related("zone__site"))
         for e in qs.filter(failure_risk_30d__isnull=False).order_by("-failure_risk_30d")[:5]],
        key=lambda e: e.failure_risk_30d, reverse=True)[:5]
    results = [{"title": e.reference, "sub": f"{'Pipe' if e.kind == 'pipe' else 'Pump'} · {e.zone.site.name}",
                "value": f"{e.failure_risk_30d * 100:.0f}%", "version": e.model_version, "url": e.get_absolute_url(),
                "danger": e.failure_risk_30d >= Decimal("0.6")} for e in equipment]
    return _card(
        "failure", "bi-activity", "30-day failure risk", "Random Forest (scikit-learn)", "Network & equipment",
        "Estimates, for each pipe and pump, the risk of a breakdown within 30 days, from its age, its past "
        "breakdowns and servicing, and its material (cast iron, steel). It learns from the history: "
        "\"was there a repair in the following month?\". Common-sense rules are enforced: being older or having "
        "more breakdowns never lowers the risk.",
        state, f"{BASELINE_VERSION}: age, recent breakdowns and status", package=pkgs["sklearn"],
        facts=facts, note=note, split=_split(_versions([WaterPipe.objects, WaterPump.objects])),
        results_title="Equipment most at risk", results=results,
        where=[("Each site page (\"30-day risk\" column) and each equipment page (\"Recalculate risk\" button)",
                reverse("infrastructure:site_list"))],
    )


def anomaly_card(pkgs, report, user) -> dict:
    from consumption.models import MeterReading
    from consumption.services.anomaly import LEAK_MIN_RATIO, MIN_SAMPLES, MODEL_VERSION, RULE_VERSION
    from quality_leaks.models import LeakIncident

    versions = _versions([MeterReading.objects])
    state = "active" if versions.get(MODEL_VERSION) and pkgs["sklearn"]["installed"] else "rule"
    flagged = MeterReading.objects.filter(is_anomaly=True)
    auto = LeakIncident.objects.filter(trigger_evidence__source="leak_detection")
    latest = {}
    for meter_id, reading_id in MeterReading.objects.order_by("meter_id", "recorded_at", "pk").values_list("meter_id", "pk"):
        latest[meter_id] = reading_id
    alerts = flagged.filter(pk__in=latest.values()).count()
    facts = [
        ("Readings analyzed", sum(n for v, n in versions.items() if v)),
        ("Possible leaks flagged", f"{flagged.count()}, including {alerts} on the latest reading of a meter (current alert)"),
        ("Incidents opened automatically", f"{auto.count()}; never a duplicate if an incident is already open on the meter"),
        ("Threshold", f"unusual for the model and at least +{(LEAK_MIN_RATIO - 1) * 100:.0f}% above the expected "
                       "consumption (same month in other years: summer watering is not a leak)"),
    ]
    note = "" if state == "active" else (
        f"The model needs scikit-learn and at least {MIN_SAMPLES} intervals between readings; below that, the rule is used.")
    results = [{"title": r.meter.serial_number, "sub": f"Reading of {r.recorded_at:%d/%m/%Y} · {r.meter.zone.site.name}",
                "value": f"score {r.anomaly_score}", "version": r.model_version,
                "url": reverse("consumption:meter_detail", args=[r.meter_id]), "danger": True}
               for r in flagged.select_related("meter__zone__site").order_by("-recorded_at")[:5]]
    return _card(
        "anomaly", "bi-droplet-half", "Leak detection", "Isolation Forest (scikit-learn, unsupervised)", "Consumption",
        "Compares each meter reading with what this meter normally uses and flags unusual increases. "
        "It needs no example of a leak. It runs automatically on every reading entered or imported; "
        "if the latest reading of a meter is flagged, a leak incident is opened.",
        state, f"{RULE_VERSION}: consumption > 1.4 × average of the previous readings", package=pkgs["sklearn"],
        facts=facts, note=note, split=_split(versions, "First reading (nothing to compare)"),
        results_title="Latest possible leaks", results=results,
        where=[("Each meter page (\"Leak detection\" box and \"Analysis\" column)", reverse("consumption:meter_list")),
               ("Incidents opened automatically", reverse("quality_leaks:incident_list") + "?status=investigation")],
    )


def forecast_card(pkgs, report, user) -> dict:
    from consumption.models import WaterMeter
    from consumption.services.forecasting import ARTIFACT, FEATURES

    artifact = load_artifact(ARTIFACT)
    active = artifact is not None and artifact.get("features") == FEATURES
    facts, note = [], ""
    if active:
        m = artifact.get("metrics", {})
        facts = [
            ("Version", artifact.get("version", "")),
            ("Trained on", artifact.get("trained_at")),
            ("Error on the test months", f"{m.get('mae_m3_per_day')} m³/day (simple average: {m.get('baseline_mae_m3_per_day')}), "
                                         f"over {m.get('test_periods')} unseen months"),
        ]
    else:
        step = _step(report, "forecast")
        note = step["message"] if step and not step["ok"] else "Not trained yet."
        note += " It usually needs at least a year of readings, so that every month has been seen."
    meters = WaterMeter.objects.filter(forecast_m3__isnull=False).select_related("zone__site").order_by("-forecast_m3")[:5]
    results = [{"title": m.serial_number, "sub": f"{m.zone.site.name} · next {m.horizon_days} days",
                "value": f"{m.forecast_m3:.0f} m³", "version": m.model_version,
                "url": reverse("consumption:meter_detail", args=[m.pk]), "danger": False} for m in meters]
    return _card(
        "forecast", "bi-graph-up-arrow", "Consumption forecast", "LightGBM (one model for all meters)", "Consumption",
        "Forecasts the consumption of each meter for the coming days by learning the effect of the seasons "
        "(holidays, summer) relative to the meter's normal level. Switched on only if it beats the simple average.",
        "active" if active else "rule", "average-daily-1: average daily use × horizon", package=pkgs["lightgbm"],
        facts=facts, note=note, split=_split(_versions([WaterMeter.objects])),
        results_title="Largest forecast consumption", results=results,
        where=[("Each meter page (\"30-day forecast\" box)", reverse("consumption:meter_list"))],
    )


def optimization_card(pkgs, report, user) -> dict:
    from sustainability.models import OptimizationRun

    runs = OptimizationRun.objects.select_related("site")
    total, with_pulp = runs.count(), runs.filter(solver="PuLP").count()
    installed = pkgs["pulp"]["installed"]
    results = [{"title": str(r), "sub": f"Budget {r.budget_tnd:.0f} TND · {len(r.recommendations)} project(s) chosen"
                                       + (f" · {r.site.name}" if r.site else ""),
                "value": f"{r.projected_savings_m3:.0f} m³", "version": r.solver, "url": r.get_absolute_url(), "danger": False}
               for r in runs[:5]]
    where = [("Savings projects", reverse("sustainability:project_list"))]
    if user.has_perm("sustainability.add_optimizationrun"):
        where.insert(0, ("Savings & audits › Optimize the budget", reverse("sustainability:optimize")))
    return _card(
        "optimization", "bi-diagram-3", "Choosing projects within budget", "PuLP (integer linear programming)",
        "Savings & audits",
        "Chooses, among the water-saving projects, the combination that saves the most m³ without exceeding the budget. "
        "The solution is optimal, where a simple \"best ratio first\" ranking can get it wrong.",
        "solver" if installed else "rule", "greedy-fallback: best m³ per TND first", package=pkgs["pulp"],
        facts=[("Optimizations run", total), ("Solved by PuLP", with_pulp)],
        note="" if installed else "PuLP is not installed: the greedy ranking is used.",
        results_title="Latest optimizations", results=results, where=where,
    )


def potability_card(pkgs, report, user) -> dict:
    from quality_leaks.models import WaterQualityTest

    tests = WaterQualityTest.objects.select_related("zone__site")
    results = [{"title": f"{t.zone.site.name} · {t.zone.code}", "sub": f"Sampled on {t.sampled_at:%d/%m/%Y}",
                "value": "—" if t.potability_probability is None else f"{t.potability_probability * 100:.0f}% of thresholds met",
                "version": t.model_version, "url": reverse("quality_leaks:test_list"),
                "danger": t.potability_probability is not None and t.potability_probability < 1}
               for t in tests.order_by("-sampled_at")[:5]]
    return _card(
        "potability", "bi-clipboard2-pulse", "Drinking-water quality", "No AI model: regulatory thresholds", "Quality & leaks",
        "Checks each water test against thresholds (pH, turbidity, chlorine, conductivity). There is no set of labelled "
        "tests to train a reliable model: a transparent rule is safer here.",
        "rule", "rules-v1: share of thresholds met", facts=[("Water tests recorded", tests.count())],
        results_title="Latest water tests", results=results,
        where=[("Quality & leaks › Water tests", reverse("quality_leaks:test_list")),
               ("Alert rules", reverse("quality_leaks:rule_list"))],
    )


def overview(user) -> dict:
    pkgs = packages()
    by_module = {p["module"]: p for p in pkgs}
    report = last_report()
    cards = [build(by_module, report, user) for build in (failure_card, anomaly_card, forecast_card, optimization_card, potability_card)]
    return {
        "packages": pkgs,
        "missing_packages": [p for p in pkgs if not p["installed"]],
        "installed_count": sum(1 for p in pkgs if p["installed"]),
        "report": report,
        "check": ml_checks.last_report(),
        "cards": cards,
        "ml_active": sum(1 for c in cards if c["state"] in ("active", "demo", "solver")),
    }
