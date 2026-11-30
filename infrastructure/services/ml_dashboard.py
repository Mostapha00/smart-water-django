"""
Tableau de bord des modèles d'IA : les données des graphiques de la page « Tableau de bord IA ».

Tout vient des résultats déjà enregistrés (risques calculés, relevés analysés, modèles entraînés), sauf la
courbe « PuLP / tri simple », recalculée pour une série de budgets et gardée en mémoire tant que les projets
ne changent pas (une dizaine de résolutions, moins d'une demi-seconde).

Chaque section renvoie des nombres simples (float, str) : le gabarit les passe aux graphiques avec json_script
et affiche les mêmes valeurs dans les tableaux (vue accessible, sans graphique).
"""
from __future__ import annotations

from datetime import datetime, timedelta
from decimal import Decimal
from statistics import mean

from django.urls import reverse
from django.utils import timezone

MONTHS_FR = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."]
HIGH_RISK = Decimal("0.6")
# variable du modèle : (libellé court de l'axe, description complète pour l'infobulle et le tableau)
FEATURE_LABELS = {
    "age_years": ("Âge", "Âge de l'équipement"),
    "corrective_2y": ("Pannes (2 ans)", "Nombre de pannes des 2 dernières années"),
    "days_since_failure": ("Dernière panne", "Jours depuis la dernière panne"),
    "preventive_2y": ("Entretiens (2 ans)", "Entretiens préventifs des 2 dernières années"),
    "is_pump": ("Pompe ou tuyau", "Pompe ou canalisation"),
    "is_metal": ("Fonte ou acier", "Canalisation métallique (fonte, acier)"),
    # Variables d'anciens modèles, si l'un d'eux est encore chargé.
    "interventions_2y": ("Interventions (2 ans)", "Interventions des 2 dernières années"),
    "days_since_last": ("Dernière intervention", "Jours depuis la dernière intervention"),
}
RISK_SERIES = [("metal", "Canalisation en fonte ou acier"), ("plastic", "Canalisation PVC ou PEHD"), ("pump", "Pompe")]
HISTORY_MONTHS = 12  # mois de mesures affichés avant les mois de test, dans le graphique de prévision
_sweep_cache: dict = {}


def month_label(when) -> str:
    local = timezone.localtime(when) if timezone.is_aware(when) else when
    return f"{MONTHS_FR[local.month - 1]} {local.year}"


def _num(value, digits=1):
    return None if value is None else round(float(value), digits)


# --- Risque de panne (Random Forest) -------------------------------------------------------------------

def risk_section() -> dict:
    from ..models import WaterPipe, WaterPump
    from .artifacts import is_ml_version
    from .risk import METALS, load_model

    today = timezone.localdate()
    series = {key: [] for key, _ in RISK_SERIES}
    rows = []
    for eq in list(WaterPipe.objects.select_related("zone__site")) + list(WaterPump.objects.select_related("zone__site")):
        if eq.kind == "pump":
            key, material = "pump", "Pompe"
        else:
            material = eq.material or "—"
            key = "metal" if material.strip().lower().startswith(METALS) else "plastic"
        age = round((today - eq.installation_date).days / 365.25, 1) if eq.installation_date else None
        risk = _num(eq.failure_risk_30d * 100 if eq.failure_risk_30d is not None else None)
        row = {"ref": eq.reference, "site": eq.zone.site.name, "series": key, "material": material, "age": age,
               "risk": risk, "status": eq.get_status_display(), "url": eq.get_absolute_url(),
               "source": "Modèle IA" if is_ml_version(eq.model_version) else ("Règle" if eq.model_version else "—")}
        rows.append(row)
        if age is not None and risk is not None:
            series[key].append({"x": age, "y": risk, "ref": eq.reference, "material": material, "site": row["site"]})
    rows.sort(key=lambda r: (r["risk"] is None, -(r["risk"] or 0), r["ref"]))
    labelled = {r["ref"] for r in rows[:2] if r["risk"] is not None}  # étiquettes directes : les deux plus à risque
    for points in series.values():
        for p in points:
            p["label"] = p["ref"] in labelled

    artifact = load_model()
    metrics = artifact.get("metrics", {}) if artifact else {}
    importance = sorted(({"label": FEATURE_LABELS.get(k, (k, k))[0], "detail": FEATURE_LABELS.get(k, (k, k))[1],
                          "value": round(v * 100, 1)} for k, v in metrics.get("feature_importance", {}).items()),
                        key=lambda f: -f["value"])
    return {
        "series": [{"key": key, "label": label, "points": series[key]} for key, label in RISK_SERIES],
        "rows": rows,
        "importance": importance,
        "active": artifact is not None,
        "version": artifact.get("version", "") if artifact else "",
        "demo": bool(metrics.get("demo")),
        "positives": metrics.get("positives"),
        "evaluation": metrics.get("evaluation"),
        "high": sum(1 for r in rows if r["risk"] is not None and r["risk"] >= float(HIGH_RISK) * 100),
        "total": len(rows),
    }


# --- Consommation : détection de fuites (Isolation Forest) et prévision (LightGBM) ------------------------

def _forecast_artifact():
    from consumption.services.forecasting import ARTIFACT, FEATURES

    from .artifacts import load_artifact

    artifact = load_artifact(ARTIFACT)
    return artifact if artifact is not None and artifact.get("features") == FEATURES else None


def _meter_choices():
    from consumption.models import MeterReading, WaterMeter

    latest = {}
    for meter_id, reading_id, flagged in MeterReading.objects.order_by("meter_id", "recorded_at", "pk").values_list("meter_id", "pk", "is_anomaly"):
        latest[meter_id] = (reading_id, bool(flagged))
    meters = [m for m in WaterMeter.objects.select_related("zone__site").order_by("serial_number") if m.pk in latest]
    return meters, {m.pk: latest[m.pk][1] for m in meters}


def meter_section(meter_id=None) -> dict | None:
    """Données du compteur choisi (par défaut : le dernier compteur en alerte, sinon le premier)."""
    from consumption.services.anomaly import meter_periods

    from .artifacts import is_ml_version

    meters, alert = _meter_choices()
    if not meters:
        return None
    by_id = {str(m.pk): m for m in meters}
    meter = by_id.get(str(meter_id or "")) or next((m for m in meters if alert[m.pk]), meters[0])

    periods = []
    for reading, rate, days, usual in meter_periods(meter):
        mid = reading.recorded_at - timedelta(days=days / 2)
        periods.append({
            "label": month_label(mid), "mid": mid, "date": timezone.localtime(reading.recorded_at).strftime("%d/%m/%Y"),
            "rate": round(rate, 2), "expected": round(usual, 2), "volume": round(rate * days, 1),
            "gap": round((rate / usual - 1) * 100) if usual else None,
            "flag": bool(reading.is_anomaly), "score": _num(reading.anomaly_score, 3),
        })

    artifact = _forecast_artifact()
    tests = []
    if artifact:
        for t in artifact.get("metrics", {}).get("test_details", []):
            if t["meter"] != meter.pk:
                continue
            when = datetime.fromisoformat(t["mid"])
            match = next((p for p in periods if abs((p["mid"] - when).total_seconds()) < 2 * 86400), None)
            if match:
                tests.append({"label": match["label"], "actual": round(t["actual"], 2), "model": round(t["model"], 2),
                              "rule": round(t["rule"], 2)})
    next_point = None
    if meter.forecast_m3 is not None and meter.horizon_days and periods:
        last_reading = meter.readings.order_by("-recorded_at", "-pk").first().recorded_at
        next_point = {"label": month_label(last_reading + timedelta(days=meter.horizon_days / 2)),
                      "rate": round(float(meter.forecast_m3) / meter.horizon_days, 2),
                      "volume": round(float(meter.forecast_m3)), "days": meter.horizon_days,
                      "ml": is_ml_version(meter.model_version), "version": meter.model_version}

    shown = periods[-HISTORY_MONTHS:]
    for p in periods:
        p.pop("mid")
    return {
        "choices": [{"id": m.pk, "label": f"{m.serial_number} · {m.zone.name}", "alert": alert[m.pk]} for m in meters],
        "meter": {"id": meter.pk, "serial": meter.serial_number, "zone": meter.zone.name, "site": meter.zone.site.name,
                  "url": reverse("consumption:meter_detail", args=[meter.pk])},
        "periods": periods,
        "flagged": sum(1 for p in periods if p["flag"]),
        "forecast": {"labels": [p["label"] for p in shown] + ([next_point["label"]] if next_point else []),
                     "measured": [p["rate"] for p in shown], "tests": tests, "next": next_point},
    }


def forecast_errors() -> dict | None:
    """Erreur moyenne en % par compteur sur les mois de test : LightGBM contre la moyenne simple."""
    from consumption.models import WaterMeter

    artifact = _forecast_artifact()
    if artifact is None:
        return None
    m = artifact.get("metrics", {})
    groups = {}
    for t in m.get("test_details", []):
        if t["actual"] > 0:
            groups.setdefault(t["meter"], []).append(t)
    serials = dict(WaterMeter.objects.filter(pk__in=groups).values_list("pk", "serial_number"))
    rows = []
    for pk, tests in groups.items():
        if pk in serials:
            rows.append({"meter": serials[pk],
                         "model": round(mean(abs(t["model"] - t["actual"]) / t["actual"] for t in tests) * 100, 1),
                         "rule": round(mean(abs(t["rule"] - t["actual"]) / t["actual"] for t in tests) * 100, 1)})
    rows.sort(key=lambda r: r["meter"])
    model, rule = m.get("mae_m3_per_day"), m.get("baseline_mae_m3_per_day")
    return {
        "rows": rows, "better": sum(1 for r in rows if r["model"] < r["rule"]),
        "mae_model": model, "mae_rule": rule, "version": artifact.get("version", ""),
        "reduction": round((1 - model / rule) * 100) if model is not None and rule else None,
    }


# --- Choix des projets sous budget (PuLP) ------------------------------------------------------------------

def _step(total: float) -> int:
    for step in (500, 1000, 2000, 5000, 10000, 20000, 50000, 100000, 200000, 500000, 1000000):
        if total / step <= 12:
            return step
    return int(total / 10) or 1


def optimization_section() -> dict | None:
    from sustainability.models import SustainabilityProject
    from sustainability.services.optimization import optimize_projects

    projects = list(SustainabilityProject.objects.filter(status__in=["proposed", "approved", "in_progress"]).order_by("pk"))
    total = float(sum((p.budget_tnd for p in projects), Decimal("0")))
    if not projects or total <= 0:
        return None
    step = _step(total)
    budgets = [step * i for i in range(1, int(total // step) + 1)] or [step]
    key = (tuple((p.pk, p.budget_tnd, p.expected_savings_m3) for p in projects), tuple(budgets))
    if key not in _sweep_cache:
        points = []
        for budget in budgets:
            result = optimize_projects(projects, budget)
            best, greedy = float(result["savings"]), float(result["greedy_savings"])
            points.append({"budget": budget, "solver": result["solver"], "best": best, "greedy": greedy,
                           "gain": best - greedy, "projects": len(result["projects"])})
        if len(_sweep_cache) > 32:
            _sweep_cache.clear()
        _sweep_cache[key] = points
    points = _sweep_cache[key]
    best = max(points, key=lambda p: (p["gain"], -p["budget"]))
    return {
        "points": points, "projects": len(projects), "total": total,
        "solver": "PuLP" if all(p["solver"] == "PuLP" for p in points) else "greedy-fallback",
        "gain": {"budget": best["budget"], "m3": best["gain"]} if best["gain"] > 0 else None,
    }


# --- Page --------------------------------------------------------------------------------------------------

def build(meter_id=None, user=None) -> dict:
    from consumption.models import MeterReading
    from quality_leaks.models import LeakIncident

    from . import ml_checks, ml_status

    status = ml_status.overview(user)
    risk = risk_section()
    meter = meter_section(meter_id)
    errors = forecast_errors()
    optimization = optimization_section()
    latest = {}
    for meter_pk, flagged in MeterReading.objects.order_by("meter_id", "recorded_at", "pk").values_list("meter_id", "is_anomaly"):
        latest[meter_pk] = bool(flagged)
    alerted = [pk for pk, flagged in latest.items() if flagged]
    investigated = (LeakIncident.objects.filter(status="investigation", meter_content_type__app_label="consumption",
                                                meter_content_type__model="watermeter", meter_object_id__in=alerted)
                    .values("meter_object_id").distinct().count())
    check = ml_checks.last_report()
    return {
        "kpis": {
            "active": status["ml_active"],
            "check": check,
            "high_risk": risk["high"], "equipment": risk["total"],
            "alerts": len(alerted),
            "investigated": investigated,
            "forecast": errors,
            "gain": optimization["gain"] if optimization else None,
        },
        "risk": risk,
        "meter": meter,
        "errors": errors,
        "optimization": optimization,
        "chart_data": {
            "risk": {"series": risk["series"], "importance": risk["importance"]},
            "meter": meter and {"periods": meter["periods"], "forecast": meter["forecast"], "serial": meter["meter"]["serial"]},
            "errors": errors and errors["rows"],
            "optimization": optimization and optimization["points"],
        },
    }
