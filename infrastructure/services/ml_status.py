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
    ("lightgbm", "LightGBM", "prévision de consommation"),
    ("pulp", "PuLP", "optimisation budgétaire"),
    ("reportlab", "ReportLab", "audit PDF"),
]
STATES = {
    "active": ("Modèle IA actif", "green"),
    "demo": ("Modèle IA · démo", "amber"),
    "rule": ("Règle de secours", ""),
    "solver": ("Solveur actif", "green"),
}


def packages() -> list[dict]:
    return [{"module": module, "name": name, "used_for": used_for, "installed": bool(importlib.util.find_spec(module))}
            for module, name, used_for in PACKAGES]


def _fmt(value):
    if isinstance(value, datetime):
        return timezone.localtime(value).strftime("%d/%m/%Y à %H:%M") if timezone.is_aware(value) else value.strftime("%d/%m/%Y à %H:%M")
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


def _split(versions, empty_label="Non calculé") -> list[dict]:
    """Répartition « calculé par un modèle / par une règle / pas encore calculé »."""
    ml = sum(n for v, n in versions.items() if is_ml_version(v))
    empty = versions.get("", 0)
    rule = sum(versions.values()) - ml - empty
    rows = [("Modèle IA", ml, "green"), ("Règle", rule, ""), (empty_label, empty, "")]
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
            ("Entraîné le", artifact.get("trained_at")),
            ("Exemples d'apprentissage", f"{m.get('samples', 0)} photos mensuelles, dont {m.get('positives', 0)} suivies d'une panne"),
            ("Test sur des mois jamais vus", f"AUC {ev['auc_model']} (règle simple : {ev['auc_rule']}) sur les {ev['test_months']} "
                                             f"derniers mois, {ev['test_positives']} pannes ; 0,5 = hasard, 1 = parfait"
             if ev else "impossible : trop peu de pannes récentes"),
            ("Variables les plus utiles", ", ".join(f"{k} ({v:.0%})" for k, v in top) or "—"),
        ]
        if state == "demo":
            note = "Trop peu de pannes enregistrées pour une prédiction fiable : le modèle montre la méthode. Il devient fiable à partir de 30 pannes."
    else:
        step = _step(report, "failure")
        note = step["message"] if step and not step["ok"] else "Pas encore entraîné."

    equipment = sorted(
        [e for qs in (WaterPipe.objects.select_related("zone__site"), WaterPump.objects.select_related("zone__site"))
         for e in qs.filter(failure_risk_30d__isnull=False).order_by("-failure_risk_30d")[:5]],
        key=lambda e: e.failure_risk_30d, reverse=True)[:5]
    results = [{"title": e.reference, "sub": f"{'Canalisation' if e.kind == 'pipe' else 'Pompe'} · {e.zone.site.name}",
                "value": f"{e.failure_risk_30d * 100:.0f} %", "version": e.model_version, "url": e.get_absolute_url(),
                "danger": e.failure_risk_30d >= Decimal("0.6")} for e in equipment]
    return _card(
        "failure", "bi-activity", "Risque de panne à 30 jours", "Random Forest (scikit-learn)", "Réseau & équipements",
        "Estime, pour chaque canalisation et pompe, le risque d'une panne dans les 30 jours, à partir de son âge, "
        "de ses pannes et entretiens passés et de sa matière (fonte, acier). Il apprend sur l'historique : "
        "« une réparation a-t-elle eu lieu dans le mois ? ». Règles de bon sens imposées : plus vieux ou plus de "
        "pannes ne fait jamais baisser le risque.",
        state, f"{BASELINE_VERSION} : âge, pannes récentes et statut", package=pkgs["sklearn"],
        facts=facts, note=note, split=_split(_versions([WaterPipe.objects, WaterPump.objects])),
        results_title="Équipements les plus à risque", results=results,
        where=[("Fiche de chaque site (colonne « Risque 30 j ») et de chaque équipement (bouton « Recalculer le risque »)",
                reverse("infrastructure:site_list"))],
    )


def anomaly_card(pkgs, report, user) -> dict:
    from consumption.models import MeterReading
    from consumption.services.anomaly import LEAK_MIN_RATIO, MIN_SAMPLES, MODEL_VERSION, RULE_VERSION
    from quality_leaks.models import LeakIncident

    versions = _versions([MeterReading.objects])
    state = "active" if versions.get(MODEL_VERSION) and pkgs["sklearn"]["installed"] else "rule"
    flagged = MeterReading.objects.filter(is_anomaly=True)
    auto = LeakIncident.objects.filter(trigger_evidence__source="detection_fuites")
    latest = {}
    for meter_id, reading_id in MeterReading.objects.order_by("meter_id", "recorded_at", "pk").values_list("meter_id", "pk"):
        latest[meter_id] = reading_id
    alerts = flagged.filter(pk__in=latest.values()).count()
    facts = [
        ("Relevés analysés", sum(n for v, n in versions.items() if v)),
        ("Fuites possibles signalées", f"{flagged.count()}, dont {alerts} sur le dernier relevé d'un compteur (alerte en cours)"),
        ("Incidents ouverts automatiquement", f"{auto.count()} ; jamais de doublon si un incident est déjà en cours sur le compteur"),
        ("Seuil", f"atypique pour le modèle et au moins +{(LEAK_MIN_RATIO - 1) * 100:.0f} % au-dessus de la consommation "
                  "attendue (même mois des autres années : l'arrosage de l'été n'est pas une fuite)"),
    ]
    note = "" if state == "active" else (
        f"Le modèle demande scikit-learn et au moins {MIN_SAMPLES} intervalles entre relevés ; en dessous, la règle est utilisée.")
    results = [{"title": r.meter.serial_number, "sub": f"Relevé du {r.recorded_at:%d/%m/%Y} · {r.meter.zone.site.name}",
                "value": f"score {r.anomaly_score}", "version": r.model_version,
                "url": reverse("consumption:meter_detail", args=[r.meter_id]), "danger": True}
               for r in flagged.select_related("meter__zone__site").order_by("-recorded_at")[:5]]
    return _card(
        "anomaly", "bi-droplet-half", "Détection de fuites", "Isolation Forest (scikit-learn, non supervisé)", "Consommation",
        "Compare chaque relevé de compteur à l'habitude de ce compteur et signale les hausses inhabituelles. "
        "Il n'a besoin d'aucun exemple de fuite. Lancé automatiquement à chaque relevé saisi ou importé ; "
        "si le dernier relevé d'un compteur est signalé, un incident de fuite est ouvert.",
        state, f"{RULE_VERSION} : consommation > 1,4 × moyenne des relevés précédents", package=pkgs["sklearn"],
        facts=facts, note=note, split=_split(versions, "Premier relevé (rien à comparer)"),
        results_title="Dernières fuites possibles", results=results,
        where=[("Fiche de chaque compteur (encadré « Détection de fuites » et colonne « Analyse »)", reverse("consumption:meter_list")),
               ("Incidents ouverts automatiquement", reverse("quality_leaks:incident_list") + "?etat=investigation")],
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
            ("Entraîné le", artifact.get("trained_at")),
            ("Erreur sur les mois de test", f"{m.get('mae_m3_per_day')} m³/jour (moyenne simple : {m.get('baseline_mae_m3_per_day')}), "
                                            f"sur {m.get('test_periods')} mois jamais vus"),
        ]
    else:
        step = _step(report, "forecast")
        note = step["message"] if step and not step["ok"] else "Pas encore entraîné."
        note += " Il faut en général au moins un an de relevés pour que chaque mois ait été vu."
    meters = WaterMeter.objects.filter(forecast_m3__isnull=False).select_related("zone__site").order_by("-forecast_m3")[:5]
    results = [{"title": m.serial_number, "sub": f"{m.zone.site.name} · {m.horizon_days} prochains jours",
                "value": f"{m.forecast_m3:.0f} m³", "version": m.model_version,
                "url": reverse("consumption:meter_detail", args=[m.pk]), "danger": False} for m in meters]
    return _card(
        "forecast", "bi-graph-up-arrow", "Prévision de consommation", "LightGBM (un modèle pour tous les compteurs)", "Consommation",
        "Prévoit la consommation des prochains jours de chaque compteur en apprenant l'effet des saisons "
        "(vacances, été) par rapport au niveau habituel du compteur. Activé seulement s'il fait mieux que la moyenne simple.",
        "active" if active else "rule", "average-daily-1 : moyenne journalière × horizon", package=pkgs["lightgbm"],
        facts=facts, note=note, split=_split(_versions([WaterMeter.objects])),
        results_title="Plus grosses consommations prévues", results=results,
        where=[("Fiche de chaque compteur (encadré « Prévision 30 jours »)", reverse("consumption:meter_list"))],
    )


def optimization_card(pkgs, report, user) -> dict:
    from sustainability.models import OptimizationRun

    runs = OptimizationRun.objects.select_related("site")
    total, with_pulp = runs.count(), runs.filter(solver="PuLP").count()
    installed = pkgs["pulp"]["installed"]
    results = [{"title": str(r), "sub": f"Budget {r.budget_tnd:.0f} TND · {len(r.recommendations)} projet(s) choisi(s)"
                                       + (f" · {r.site.name}" if r.site else ""),
                "value": f"{r.projected_savings_m3:.0f} m³", "version": r.solver, "url": r.get_absolute_url(), "danger": False}
               for r in runs[:5]]
    where = [("Projets d'économie", reverse("sustainability:project_list"))]
    if user.has_perm("sustainability.add_optimizationrun"):
        where.insert(0, ("Économies & audits › Optimiser le budget", reverse("sustainability:optimize")))
    return _card(
        "optimization", "bi-diagram-3", "Choix des projets sous budget", "PuLP (programmation linéaire en nombres entiers)",
        "Économies & audits",
        "Choisit, parmi les projets d'économie d'eau, la combinaison qui économise le plus de m³ sans dépasser le budget. "
        "La solution est optimale, là où un simple tri « meilleur rapport d'abord » peut se tromper.",
        "solver" if installed else "rule", "greedy-fallback : meilleur rapport m³/TND d'abord", package=pkgs["pulp"],
        facts=[("Optimisations lancées", total), ("Résolues par PuLP", with_pulp)],
        note="" if installed else "PuLP n'est pas installé : le tri glouton est utilisé.",
        results_title="Dernières optimisations", results=results, where=where,
    )


def potability_card(pkgs, report, user) -> dict:
    from quality_leaks.models import WaterQualityTest

    tests = WaterQualityTest.objects.select_related("zone__site")
    results = [{"title": f"{t.zone.site.name} · {t.zone.code}", "sub": f"Prélevé le {t.sampled_at:%d/%m/%Y}",
                "value": "—" if t.potability_probability is None else f"{t.potability_probability * 100:.0f} % des seuils",
                "version": t.model_version, "url": reverse("quality_leaks:test_list"),
                "danger": t.potability_probability is not None and t.potability_probability < 1}
               for t in tests.order_by("-sampled_at")[:5]]
    return _card(
        "potability", "bi-clipboard2-pulse", "Potabilité de l'eau", "Pas de modèle d'IA : seuils réglementaires", "Qualité & fuites",
        "Vérifie chaque analyse d'eau par des seuils (pH, turbidité, chlore, conductivité). Aucun jeu d'analyses étiquetées "
        "n'existe pour entraîner un modèle fiable : une règle transparente est plus sûre ici.",
        "rule", "rules-v1 : part des seuils respectés", facts=[("Analyses enregistrées", tests.count())],
        results_title="Dernières analyses", results=results,
        where=[("Qualité & fuites › Analyses", reverse("quality_leaks:test_list")),
               ("Règles d'alerte", reverse("quality_leaks:rule_list"))],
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
