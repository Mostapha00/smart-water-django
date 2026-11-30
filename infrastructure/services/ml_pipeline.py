"""
Entraînement des modèles d'IA puis recalcul de toutes les prédictions.

Utilisé par la commande « python manage.py train_models » et par le bouton « Entraîner les modèles »
de la page Intelligence artificielle (administrateurs). Le résultat du dernier passage est écrit dans
AQUAMIND_ML_DIR/last_training.json (texte JSON, jamais exécuté) pour être affiché sur cette page.

1. Random Forest    : risque de panne à 30 jours (infrastructure)
2. LightGBM         : prévision de consommation (consumption), activé seulement s'il bat la moyenne
3. Isolation Forest : fuites possibles sur les relevés (consumption), ajusté à chaque analyse
"""
from __future__ import annotations

import json
import logging
from datetime import datetime

from django.core.exceptions import ValidationError
from django.utils import timezone

from .artifacts import ml_dir

REPORT_FILE = "last_training.json"
logger = logging.getLogger(__name__)


def run(predict_only: bool = False, user=None) -> dict:
    """Entraîne (sauf predict_only), recalcule tout, enregistre et renvoie le rapport."""
    from consumption.models import WaterMeter
    from consumption.services.anomaly import analyze
    from consumption.services.forecasting import train_consumption_model

    from ..models import WaterPipe, WaterPump
    from .risk_training import train_failure_model

    steps = []
    if not predict_only:
        steps.append(_train("failure", "Random Forest · risque de panne", train_failure_model, _describe_failure))
        steps.append(_train("forecast", "LightGBM · prévision de consommation", train_consumption_model, _describe_forecast))

    risk = {}
    for eq in list(WaterPipe.objects.prefetch_related("maintenance_works")) + list(WaterPump.objects.prefetch_related("maintenance_works")):
        eq.predict_failure_30d()
        risk[eq.model_version] = risk.get(eq.model_version, 0) + 1

    forecast = {}
    for meter in WaterMeter.objects.prefetch_related("readings"):
        if meter.forecast_consumption() is not None:
            forecast[meter.model_version] = forecast.get(meter.model_version, 0) + 1

    anomalies = analyze()
    report = {
        "ran_at": timezone.now().isoformat(),
        "by": user.get_username() if user is not None else "commande train_models",
        "predict_only": predict_only,
        "steps": steps,
        "risk_versions": risk,
        "forecast_versions": forecast,
        "anomalies": anomalies,
    }
    _write_report(report)
    return report


def last_report() -> dict | None:
    """Rapport du dernier passage, ou None (jamais lancé, ou fichier illisible)."""
    try:
        report = json.loads((ml_dir() / REPORT_FILE).read_text(encoding="utf-8"))
        report["ran_at"] = datetime.fromisoformat(report["ran_at"])
        return report
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _write_report(report: dict) -> None:
    path = ml_dir() / REPORT_FILE
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(path)
    except OSError:
        logger.warning("Rapport d'entraînement non enregistré : %s", path, exc_info=True)


def _train(key, label, train, describe) -> dict:
    try:
        result = train()
    except ValidationError as exc:
        return {"key": key, "label": label, "ok": False, "version": "",
                "message": f"Non activé. {' '.join(exc.messages)} La règle simple reste utilisée.",
                "details": [], "warning": ""}
    details, warning = describe(result)
    return {"key": key, "label": label, "ok": True, "version": result["version"],
            "message": f"Entraîné, version {result['version']}.", "details": details, "warning": warning}


def _describe_failure(r):
    from .risk_training import RELIABLE_POSITIVES

    top = sorted(r["feature_importance"].items(), key=lambda kv: kv[1], reverse=True)
    details = [
        f"{r['samples']} périodes d'apprentissage, dont {r['positives']} suivie(s) d'une panne.",
        "Variables les plus utiles : " + ", ".join(f"{k} ({v:.0%})" for k, v in top[:3]),
    ]
    e = r.get("evaluation")
    if e:
        details.append(
            f"Test sur les {e['test_months']} derniers mois (jamais vus, {e['test_positives']} panne(s)) : "
            f"AUC {e['auc_model']} pour le modèle, {e['auc_rule']} pour la règle simple (0,5 = hasard, 1 = parfait).")
    else:
        details.append("Test impossible : pas assez de pannes sur les derniers mois pour comparer le modèle à la règle.")
    warning = (f"Modèle de DÉMONSTRATION : moins de {RELIABLE_POSITIVES} pannes enregistrées, "
               "ses prédictions ne sont pas fiables.") if r["demo"] else ""
    return details, warning


def _describe_forecast(r):
    from consumption.services.forecasting import TEST_PERIODS

    details = [f"{r['train_periods']} périodes d'apprentissage, {r['test_periods']} périodes de test "
               f"(les {TEST_PERIODS} derniers mois de chaque compteur, jamais vus)."]
    if "mae_m3_per_day" in r:
        details.append(f"Erreur moyenne : LightGBM {r['mae_m3_per_day']} m³/jour, "
                       f"moyenne simple {r['baseline_mae_m3_per_day']} m³/jour : le modèle est meilleur que la règle.")
    return details, ""
