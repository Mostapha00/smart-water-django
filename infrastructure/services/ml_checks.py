"""
Vérification des modèles d'IA sur des cas contrôlés, où la bonne réponse est connue d'avance.

Utilisé par « python manage.py check_ml » et par le bouton « Vérifier les modèles » de la page Intelligence
artificielle. Rien n'est modifié : les compteurs de test sont créés dans une transaction ANNULÉE à la fin, et les
modèles entraînés sont seulement lus. Le résultat est écrit dans AQUAMIND_ML_DIR/last_check.json (texte JSON,
jamais exécuté) pour être affiché sur la page.

Chaque vérification renvoie un statut :
- pass : le modèle est actif et donne les bonnes réponses ;
- fail : problème à corriger (modèle non entraîné, mauvaise réponse...), la raison est donnée ;
- skip : paquet absent, la règle de secours est utilisée (ce n'est pas une panne de l'application).
Chaque ligne de détail a un niveau : ok, fail, warn (à surveiller) ou info.
"""
from __future__ import annotations

import importlib.util
import json
import logging
from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

from django.db import transaction
from django.utils import timezone

from .artifacts import ml_dir

REPORT_FILE = "last_check.json"
MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
logger = logging.getLogger(__name__)


def _installed(module: str) -> bool:
    return bool(importlib.util.find_spec(module))


def _result(key, title, lines, skip_reason=None) -> dict:
    if skip_reason:
        return {"key": key, "title": title, "status": "skip", "lines": [["info", skip_reason]]}
    status = "fail" if any(level == "fail" for level, _ in lines) else "pass"
    return {"key": key, "title": title, "status": status, "lines": [[level, text] for level, text in lines]}


def _pct(p) -> str:
    return f"{p * 100:.0f}%"


def _training_reason(key) -> str:
    from .ml_pipeline import last_report

    for step in (last_report() or {}).get("steps", []):
        if step.get("key") == key and not step.get("ok"):
            return " Last training: " + step.get("message", "")
    return ""


# --- Cas de test : compteurs créés dans la transaction annulée -------------------------------------------

def _month_starts(count: int) -> list[date]:
    """Les `count` derniers 1er du mois, jusqu'au 1er du mois courant inclus."""
    d = timezone.localdate().replace(day=1)
    out = [d]
    for _ in range(count - 1):
        d = (d - timedelta(days=1)).replace(day=1)
        out.append(d)
    return out[::-1]


def _probe_meter(zone, serial, coefficient, base=40.0):
    """Compteur de test avec 30 mois de relevés : consommation journalière = base × coefficient(mois consommé, i)."""
    from consumption.models import MeterReading, WaterMeter

    meter = WaterMeter.objects.create(zone=zone, serial_number=serial, customer_category="commercial")
    dates = _month_starts(31)
    index = Decimal("1000")
    MeterReading.objects.create(meter=meter, recorded_at=timezone.make_aware(datetime.combine(dates[0], datetime.min.time())), index_m3=index)
    for i, (start, end) in enumerate(zip(dates, dates[1:])):
        wobble = 1 + 0.03 * ((i % 3) - 1)  # ± 3 % : une consommation réelle n'est jamais parfaitement plate
        rate = base * coefficient(start.month, i, len(dates) - 2) * wobble
        index += Decimal(str(round(rate * (end - start).days, 3)))
        MeterReading.objects.create(meter=meter, recorded_at=timezone.make_aware(datetime.combine(end, datetime.min.time())), index_m3=index)
    return meter


def _probe_zone():
    from ..models import Site, WaterZone

    zone = WaterZone.objects.first()
    if zone is None:
        site = Site.objects.create(code="CHECK-AI", name="AI check", governorate="Tunis")
        zone = WaterZone.objects.create(site=site, code="Z-CHECK", name="Check zone")
    return zone


class _Rollback(Exception):
    pass


# --- Vérifications ----------------------------------------------------------------------------------------

def check_failure() -> dict:
    from ..models import WaterPipe, WaterPump
    from .risk import load_model
    from .risk_training import AUC_TOLERANCE

    key, title = "failure", "Random Forest · 30-day failure risk"
    if not _installed("sklearn"):
        return _result(key, title, [], "scikit-learn is not installed: the baseline-0.1 rule is used.")
    artifact = load_model()
    if artifact is None:
        return _result(key, title, [("fail", "No active Random Forest: click \"Train the models\" "
                                             "or run python manage.py train_models." + _training_reason(key))])
    m = artifact.get("metrics", {})
    lines = [("info", f"Model {artifact.get('version')}: {m.get('positives', 0)} breakdowns learned from "
                      f"{m.get('samples', 0)} monthly snapshots" + (" (demo: fewer than 30 breakdowns)" if m.get("demo") else "") + ".")]
    ev = m.get("evaluation")
    if ev:
        good = ev["auc_model"] >= ev["auc_rule"] - AUC_TOLERANCE
        lines.append(("ok" if good else "fail",
                      f"Test on the last {ev['test_months']} months, never seen ({ev['test_positives']} breakdowns): "
                      f"AUC {ev['auc_model']} for the model, {ev['auc_rule']} for the rule (0.5 = chance, 1 = perfect)."))
    else:
        lines.append(("warn", "No evaluation: too few breakdowns in the last months to test the model."))

    model, feats = artifact["model"], artifact["features"]
    positive = list(model.classes_).index(1)

    def risk(**values):
        row = {"age_years": 0, "interventions_2y": 0, "corrective_2y": 0, "preventive_2y": 0, "days_since_last": 3650,
               "days_since_failure": 3650, "is_pump": 0, "is_metal": 0, **values}
        return float(model.predict_proba([[row[k] for k in feats]])[0][positive])

    young = risk(age_years=3)
    worn_values = dict(age_years=28, corrective_2y=3, interventions_2y=3, days_since_failure=25, days_since_last=25, is_metal=1)
    worn = risk(**worn_values)
    lines.append(("ok" if worn > young else "fail",
                  f"3-year-old HDPE pipe with no breakdown: {_pct(young)}; 28-year-old cast-iron pipe with 3 breakdowns "
                  f"in 2 years, the last one 25 days ago: {_pct(worn)}. The most worn must be the most at risk."))
    ages = [5, 15, 25, 35]
    by_age = [risk(**{**worn_values, "age_years": a}) for a in ages]
    lines.append(("ok" if all(b >= a - 1e-9 for a, b in zip(by_age, by_age[1:])) else "fail",
                  "Getting older never lowers the risk (" + ", ".join(f"{a} years: {_pct(p)}" for a, p in zip(ages, by_age)) + ")."))

    equipment = list(WaterPipe.objects.only("model_version")) + list(WaterPump.objects.only("model_version"))
    current = sum(1 for e in equipment if e.model_version == artifact.get("version"))
    if equipment:
        lines.append(("ok" if current == len(equipment) else "warn",
                      f"{current} of {len(equipment)} piece(s) of equipment calculated by this model"
                      + ("." if current == len(equipment) else ": click \"Train the models\".")))
    return _result(key, title, lines)


def check_anomaly() -> dict:
    from consumption.services.anomaly import MODEL_VERSION, analyze
    from quality_leaks.services import open_incidents_for

    key, title = "anomaly", "Isolation Forest · leak detection"
    if not _installed("sklearn"):
        return _result(key, title, [], "scikit-learn is not installed: the rolling-ratio-1 rule is used.")
    lines = []
    try:
        with transaction.atomic():
            zone = _probe_zone()
            peak_month = _month_starts(31)[-2].month
            leak = _probe_meter(zone, "CHECK-AI-LEAK", lambda month, i, n: 1.6 if i == n else 1.0)
            drop = _probe_meter(zone, "CHECK-AI-DROP", lambda month, i, n: 0.4 if i == n else 1.0)
            season = _probe_meter(zone, "CHECK-AI-SEASON", lambda month, i, n: 2.0 if month == peak_month else 1.0)
            result = analyze(meters=[leak, drop, season])
            readings = {m.serial_number: list(m.readings.order_by("recorded_at")) for m in (leak, drop, season)}
            last_leak, last_drop, last_season = (readings[s][-1] for s in ("CHECK-AI-LEAK", "CHECK-AI-DROP", "CHECK-AI-SEASON"))
            lines.append(("ok" if result["version"] == MODEL_VERSION else "fail",
                          f"Model used: {result['version']} (fitted on {result['analyzed']} test readings "
                          "and all the real readings)."))
            lines.append(("ok" if last_leak.is_anomaly else "fail",
                          f"Sudden +60% rise on the latest reading: {'flagged' if last_leak.is_anomaly else 'NOT flagged'} "
                          f"(score {last_leak.anomaly_score})."))
            incident = open_incidents_for(leak).first()
            lines.append(("ok" if incident else "fail",
                          "Leak incident opened automatically for this meter." if incident
                          else "No incident opened for the rise."))
            lines.append(("ok" if not last_drop.is_anomaly else "fail",
                          f"-60% drop: {'not flagged (a drop is not a leak)' if not last_drop.is_anomaly else 'wrongly flagged'}."))
            lines.append(("ok" if not last_season.is_anomaly else "fail",
                          f"Seasonal peak (× 2 every {MONTHS[peak_month - 1]}, as in previous years): "
                          f"{'not flagged' if not last_season.is_anomaly else 'wrongly flagged'}."))
            false_alarms = sum(1 for serial, rs in readings.items() for r in rs[:-1] if r.is_anomaly)
            lines.append(("ok" if not false_alarms else "fail",
                          f"False alarms on the {sum(len(rs) - 1 for rs in readings.values())} other test readings: {false_alarms}."))
            raise _Rollback
    except _Rollback:
        pass
    return _result(key, title, lines)


def check_forecast() -> dict:
    from consumption.models import WaterMeter
    from consumption.services.forecasting import ARTIFACT, FEATURES, predict

    from .artifacts import load_artifact

    key, title = "forecast", "LightGBM · consumption forecast"
    if not _installed("lightgbm"):
        return _result(key, title, [], "LightGBM is not installed: the average-daily-1 rule is used.")
    artifact = load_artifact(ARTIFACT)
    if artifact is None or artifact.get("features") != FEATURES:
        return _result(key, title, [("fail", "No active LightGBM model: click \"Train the models\" "
                                             "or run python manage.py train_models." + _training_reason(key))])
    m = artifact.get("metrics", {})
    lines = [("ok" if m.get("mae_m3_per_day", 1) < m.get("baseline_mae_m3_per_day", 0) else "fail",
              f"Error on the test months (never seen): {m.get('mae_m3_per_day')} m³/day for LightGBM, "
              f"{m.get('baseline_mae_m3_per_day')} m³/day for the simple average.")]
    try:
        with transaction.atomic():
            target_month = (timezone.localdate().replace(day=1) + timedelta(days=15)).month
            base = 40.0
            meter = _probe_meter(_probe_zone(), "CHECK-AI-FORECAST", lambda month, i, n: 0.25 if month == target_month else 1.0, base)
            learned = predict(meter, 30)
            readings = list(meter.readings.order_by("recorded_at"))
            average = float(readings[-1].index_m3 - readings[0].index_m3) / (readings[-1].recorded_at - readings[0].recorded_at).days * 30
            expected = base * 0.25 * 30
            if learned is None:
                lines.append(("fail", "The model could not calculate a forecast for the test meter."))
            else:
                closer = abs(learned[0] - expected) < abs(average - expected)
                lines.append(("ok" if closer else "fail",
                              f"Test meter closed every {MONTHS[target_month - 1]} (× 0.25): for the next 30 days, "
                              f"LightGBM forecasts {learned[0]:.0f} m³, the simple average {average:.0f} m³, expected ≈ {expected:.0f} m³."))
            raise _Rollback
    except _Rollback:
        pass
    meters = list(WaterMeter.objects.filter(forecast_m3__isnull=False).only("model_version"))
    current = sum(1 for x in meters if x.model_version == artifact.get("version"))
    if meters:
        lines.append(("ok" if current == len(meters) else "warn",
                      f"{current} of {len(meters)} meter(s) forecast by this model"
                      + ("." if current == len(meters) else ": click \"Train the models\".")))
    return _result(key, title, lines)


def check_optimization() -> dict:
    from sustainability.services.optimization import optimize_projects

    key, title = "optimization", "PuLP · choosing projects within budget"
    if not _installed("pulp"):
        return _result(key, title, [], "PuLP is not installed: the greedy ranking is used.")
    projects = [SimpleNamespace(pk=i, name=name, budget_tnd=Decimal(cost), expected_savings_m3=Decimal(m3),
                                expected_annual_savings_tnd=Decimal(m3))
                for i, (name, cost, m3) in enumerate((("A", 60, 61), ("B", 50, 45), ("C", 50, 45)), start=1)]
    result = optimize_projects(projects, 100)
    chosen = sorted(p.name for p in result["projects"])
    lines = [
        ("ok" if result["solver"] == "PuLP" else "fail", f"Solver used: {result['solver']}."),
        ("ok" if chosen == ["B", "C"] and result["savings"] == 90 else "fail",
         f"Budget 100 TND; A costs 60 for 61 m³, B and C cost 50 for 45 m³ each. Choice: {' + '.join(chosen) or 'none'} "
         f"= {result['savings']:.0f} m³ (optimum: B + C = 90 m³)."),
        ("info", f"A \"best m³ per TND first\" ranking would have taken {' + '.join(p.name for p in result['greedy_projects'])} "
                 f"= {result['greedy_savings']:.0f} m³ only."),
    ]
    return _result(key, title, lines)


def check_potability() -> dict:
    from quality_leaks.models import WaterQualityTest

    key, title = "potability", "Drinking water · regulatory thresholds (rule, not AI)"
    cases = [
        ("Compliant water (pH 7.4, turbidity 0.8 NTU, chlorine 0.3 mg/L, conductivity 900 µS/cm)",
         dict(ph="7.4", turbidity_ntu="0.8", chlorine_mg_l="0.3", conductivity_us_cm="900"), Decimal("1")),
        ("Cloudy water (turbidity 8.5 NTU > 5)",
         dict(ph="7.2", turbidity_ntu="8.5", chlorine_mg_l="0.3", conductivity_us_cm="620"), Decimal("0.75")),
        ("pH 9.1 and chlorine 0.05 mg/L outside thresholds",
         dict(ph="9.1", turbidity_ntu="1", chlorine_mg_l="0.05", conductivity_us_cm="900"), Decimal("0.5")),
    ]
    lines = []
    for label, values, expected in cases:
        test = WaterQualityTest(**{k: Decimal(v) for k, v in values.items()})
        got = test.classify_potability(save=False)
        lines.append(("ok" if got == expected else "fail", f"{label}: {_pct(got)} of thresholds met (expected {_pct(expected)})."))
    return _result(key, title, lines)


CHECKS = [check_failure, check_anomaly, check_forecast, check_optimization, check_potability]


def run(user=None) -> dict:
    """Lance toutes les vérifications, enregistre et renvoie le rapport."""
    checks = []
    for check in CHECKS:
        try:
            checks.append(check())
        except Exception as exc:  # une vérification qui plante est un échec, pas une erreur 500
            logger.exception("Check %s failed", check.__name__)
            checks.append({"key": check.__name__.removeprefix("check_"), "title": check.__name__, "status": "fail",
                           "lines": [["fail", f"Error during the check: {exc}"]]})
    report = {
        "ran_at": timezone.now().isoformat(),
        "by": user.get_username() if user is not None else "check_ml command",
        "checks": checks,
        "passed": sum(1 for c in checks if c["status"] == "pass"),
        "failed": sum(1 for c in checks if c["status"] == "fail"),
        "skipped": sum(1 for c in checks if c["status"] == "skip"),
    }
    path = ml_dir() / REPORT_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        logger.warning("Check report not saved: %s", path, exc_info=True)
    return report


def last_report() -> dict | None:
    """Rapport de la dernière vérification, ou None (jamais lancée, ou fichier illisible)."""
    try:
        report = json.loads((ml_dir() / REPORT_FILE).read_text(encoding="utf-8"))
        report["ran_at"] = datetime.fromisoformat(report["ran_at"])
        return report
    except (OSError, ValueError, KeyError, TypeError):
        return None
