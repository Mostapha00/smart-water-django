"""
Entraînement du Random Forest de risque de panne à 30 jours (commande train_models ou page Intelligence artificielle).

Jeu de données : pour chaque équipement, une « photo » par mois sur les 24 derniers mois.
- Variables (MODEL_FEATURES) calculées avec les seules interventions ANTÉRIEURES à la photo.
- Étiquette : 1 si une intervention corrective est planifiée dans les 30 jours qui suivent, sinon 0.
Les 30 derniers jours sont exclus : on ne sait pas encore s'ils se termineront par une panne.

Contraintes de bon sens (monotonic_cst) : à variables égales par ailleurs, un équipement plus vieux, avec plus
de pannes récentes ou dont la dernière panne est plus proche ne peut jamais obtenir un risque plus FAIBLE.
Sans elles, avec peu de pannes, la forêt peut apprendre l'inverse par hasard (« il vient d'être réparé, donc
il ne cassera plus »).

Évaluation honnête : un premier modèle est entraîné sur les 18 premiers mois puis testé sur les 6 derniers
(jamais vus), et comparé à la règle simple sur les mêmes photos avec l'AUC (probabilité de classer une période
suivie d'une panne au-dessus d'une période sans panne : 0,5 = hasard, 1 = parfait). Le modèle n'est PAS activé
s'il fait nettement moins bien que la règle, c'est-à-dire avec une AUC inférieure de plus de AUC_TOLERANCE :
mesurée sur une dizaine de pannes, une AUC n'est connue qu'à ± 0,1 près, un écart plus petit n'est que du bruit.
Le modèle final apprend ensuite sur les 24 mois.

Avec moins de RELIABLE_POSITIVES pannes, le modèle est marqué « démo » : il montre la méthode, pas une
prédiction fiable.
"""
from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from django.core.exceptions import ValidationError
from django.utils import timezone

from ..models import WaterPipe, WaterPump
from .artifacts import artifact_path, save_artifact
from .risk import ARTIFACT, MODEL_FEATURES, baseline_risk, features, model_path

HORIZON = timedelta(days=30)
MONTHS = 24
TEST_MONTHS = 6          # les 6 dernières photos servent de test
MIN_PER_CLASS = 3        # en dessous, impossible d'entraîner un classifieur
RELIABLE_POSITIVES = 30  # en dessous, le modèle est une démonstration
AUC_TOLERANCE = 0.1      # écart d'AUC toléré avec la règle : l'incertitude d'une AUC mesurée sur une dizaine de pannes
# +1 : le risque ne peut que monter avec la variable ; -1 : que baisser (les autres variables sont libres).
MONOTONIC = {"age_years": 1, "corrective_2y": 1, "days_since_failure": -1}


def snapshot_dates(now=None, months=MONTHS):
    now = now or timezone.now()
    end = now - HORIZON
    return [end - timedelta(days=30 * i) for i in range(months)][::-1]


def _dataset(now=None, months=MONTHS):
    """Renvoie (X, y, mois) : variables, étiquettes 0/1 et numéro de la photo (0 = la plus ancienne)."""
    X, y, period = [], [], []
    equipment = list(WaterPipe.objects.prefetch_related("maintenance_works")) + list(WaterPump.objects.prefetch_related("maintenance_works"))
    dates = snapshot_dates(now, months)
    for eq in equipment:
        works = list(eq.maintenance_works.all())
        for i, as_of in enumerate(dates):
            if eq.installation_date and eq.installation_date > timezone.localtime(as_of).date():
                continue  # pas encore installé à cette date
            f = features(eq, as_of=as_of, works=works)
            X.append([f[k] for k in MODEL_FEATURES])
            y.append(int(any(w.maintenance_type == "corrective" and as_of <= w.scheduled_at < as_of + HORIZON for w in works)))
            period.append(i)
    return X, y, period


def build_dataset(now=None, months=MONTHS):
    """Renvoie (X, y) : listes de variables et d'étiquettes 0/1."""
    X, y, _period = _dataset(now, months)
    return X, y


def _new_model():
    from sklearn.ensemble import RandomForestClassifier

    return RandomForestClassifier(
        n_estimators=200, max_depth=4, min_samples_leaf=3, class_weight="balanced", random_state=42, n_jobs=1,
        monotonic_cst=[MONOTONIC.get(k, 0) for k in MODEL_FEATURES],
    )


def rule_score(row) -> float:
    """Règle simple sur les mêmes variables que le modèle (le statut passé n'est pas connu : « en service »)."""
    return baseline_risk({**dict(zip(MODEL_FEATURES, row)), "status_watch": 0, "status_broken": 0})


def evaluate(X, y, period, months=MONTHS) -> dict | None:
    """AUC du modèle et de la règle sur les TEST_MONTHS dernières photos ; None si le test est impossible."""
    from sklearn.metrics import roc_auc_score

    split = months - TEST_MONTHS
    train = [i for i, p in enumerate(period) if p < split]
    test = [i for i, p in enumerate(period) if p >= split]
    y_train, y_test = [y[i] for i in train], [y[i] for i in test]
    if min(sum(y_train), len(y_train) - sum(y_train)) < MIN_PER_CLASS or not 0 < sum(y_test) < len(y_test):
        return None
    model = _new_model().fit([X[i] for i in train], y_train)
    proba = model.predict_proba([X[i] for i in test])[:, list(model.classes_).index(1)]
    return {
        "test_months": TEST_MONTHS, "test_samples": len(test), "test_positives": sum(y_test),
        "auc_model": round(float(roc_auc_score(y_test, proba)), 3),
        "auc_rule": round(float(roc_auc_score(y_test, [rule_score(X[i]) for i in test])), 3),
    }


def train_failure_model(now=None) -> dict:
    try:
        import sklearn  # noqa: F401
    except ImportError as exc:
        raise ValidationError("Installez requirements-ml.txt pour entraîner le Random Forest.") from exc

    X, y, period = _dataset(now)
    positives, negatives = sum(y), len(y) - sum(y)
    if positives < MIN_PER_CLASS or negatives < MIN_PER_CLASS:
        raise ValidationError(
            f"Pas assez d'historique : {positives} panne(s) et {negatives} période(s) sans panne "
            f"(au moins {MIN_PER_CLASS} de chaque). Enregistrez des interventions correctives."
        )
    evaluation = evaluate(X, y, period)
    if evaluation and evaluation["auc_model"] < evaluation["auc_rule"] - AUC_TOLERANCE:
        Path(model_path() or artifact_path(ARTIFACT)).unlink(missing_ok=True)  # un ancien modèle ne doit pas rester actif
        raise ValidationError(
            f"Le Random Forest fait nettement moins bien que la règle simple sur les {TEST_MONTHS} derniers mois "
            f"(AUC {evaluation['auc_model']} contre {evaluation['auc_rule']}) : modèle non activé."
        )
    model = _new_model().fit(X, y)
    trained_at = timezone.now()
    metrics = {
        "samples": len(y), "positives": positives, "negatives": negatives,
        "demo": positives < RELIABLE_POSITIVES,
        "evaluation": evaluation,
        "feature_importance": {k: round(float(v), 3) for k, v in zip(MODEL_FEATURES, model.feature_importances_)},
    }
    version = f"random-forest-{trained_at:%Y%m%d-%H%M}"
    path = save_artifact(ARTIFACT, {"model": model, "features": MODEL_FEATURES, "version": version,
                                    "trained_at": trained_at, "metrics": metrics}, model_path())
    return {"version": version, "path": str(path), **metrics}
