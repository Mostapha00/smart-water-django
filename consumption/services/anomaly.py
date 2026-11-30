"""
Détection de consommations anormales (fuites possibles) sur les relevés de compteurs.

Isolation Forest (non supervisé : aucun exemple de fuite n'est nécessaire), ajusté sur les intervalles
entre relevés de TOUS les compteurs. Chaque intervalle est comparé à la consommation ATTENDUE pour ce
compteur à cette période, pour comparer une usine et une école, et l'été à l'hiver :
- attendue = médiane de la MÊME période (± 20 jours) des autres années du compteur, où la médiane
  générale du compteur compte pour une voix de plus (sans autre année : la médiane générale). Ainsi
  l'arrosage de juillet ou la fermeture d'août d'une université ne sont pas des fuites s'ils se
  répètent chaque année, et une seule année anormale ne fausse pas l'attente des autres ;
- écart       : consommation journalière / attendue (en log) ;
- variation   : écart de cet intervalle - écart de l'intervalle précédent.
(La durée de l'intervalle n'est volontairement PAS une variable : un mois de février plus court
n'est pas une fuite.)

Un relevé est signalé (is_anomaly) s'il est atypique pour le modèle ET au moins LEAK_MIN_RATIO fois
la consommation attendue : une fuite augmente nettement la consommation, une baisse n'en est pas une.
anomaly_score > 0 = atypique (plus il est grand, plus c'est inhabituel). Ce n'est PAS une probabilité.

Sans scikit-learn ou avec moins de MIN_SAMPLES intervalles : règle simple « rolling-ratio-1 »
(consommation > 1,4 × moyenne des intervalles précédents).

Si le DERNIER relevé d'un compteur est signalé, un incident de fuite est ouvert automatiquement
(quality_leaks/services.py), sans doublon tant qu'un incident est en investigation.
"""
from __future__ import annotations

import math
from bisect import bisect_left, bisect_right
from datetime import timedelta
from decimal import Decimal
from statistics import median

from django.utils import timezone

MODEL_VERSION = "isolation-forest-1"
RULE_VERSION = "rolling-ratio-1"
MIN_SAMPLES = 20
MAX_SAMPLES = 20000
LEAK_MIN_RATIO = 1.3  # au moins +30 % par rapport à la consommation attendue
SEASON_TOLERANCE_DAYS = 20
YEAR_DAYS = 365.25
EPS = 1e-6


def _intervals(readings):
    """[(reading, rate_per_day, days)] pour chaque relevé qui a un relevé précédent."""
    out = []
    for prev, cur in zip(readings, readings[1:]):
        days = (cur.recorded_at - prev.recorded_at).total_seconds() / 86400
        volume = float(cur.index_m3 - prev.index_m3)
        if days > 0 and volume >= 0:
            out.append((cur, volume / days, days))
    return out


def expected_rates(intervals) -> list[float]:
    """Consommation journalière attendue pour chaque intervalle (même période des autres années + médiane générale)."""
    rates = [rate for _, rate, _ in intervals]
    if not rates:
        return []
    overall = median(rates)
    # Milieu de chaque intervalle, en jours ; les intervalles sont triés, donc les milieux aussi.
    mids = [(reading.recorded_at - timedelta(days=days / 2)).timestamp() / 86400 for reading, _, days in intervals]
    years = int((mids[-1] - mids[0]) / YEAR_DAYS) + 1
    out = []
    for i, mid in enumerate(mids):
        same = []
        for k in range(-years, years + 1):
            if k == 0:
                continue
            centre = mid + k * YEAR_DAYS
            lo = bisect_left(mids, centre - SEASON_TOLERANCE_DAYS)
            hi = bisect_right(mids, centre + SEASON_TOLERANCE_DAYS)
            same.extend(rates[lo:hi])
        # La médiane générale compte pour une voix : une seule année anormale (fuite, fermeture) ne peut pas
        # fausser l'attente des autres années, alors qu'un profil qui se répète chaque année l'emporte.
        out.append(median(same + [overall]))
    return out


def meter_periods(meter) -> list[tuple]:
    """[(relevé, m³/jour, jours, attendu en m³/jour)] pour chaque intervalle du compteur (graphiques).

    « Attendu » est exactement la référence à laquelle la détection compare le relevé.
    """
    intervals = _intervals(sorted(meter.readings.all(), key=lambda r: (r.recorded_at, r.pk)))
    return [(reading, rate, days, usual) for (reading, rate, days), usual in zip(intervals, expected_rates(intervals))]


def _features(intervals, expected):
    rows, previous = [], None
    for (_, rate, _), usual in zip(intervals, expected):
        gap = math.log((rate + EPS) / (usual + EPS))
        rows.append([gap, gap - (previous if previous is not None else gap)])
        previous = gap
    return rows


def analyze(meters=None) -> dict:
    """Analyse les relevés et enregistre score, drapeau, version et date. Renvoie un résumé."""
    from consumption.models import MeterReading, WaterMeter

    all_meters = list(WaterMeter.objects.prefetch_related("readings"))
    targets = {m.pk for m in meters} if meters is not None else {m.pk for m in all_meters}
    per_meter = {m.pk: _intervals(sorted(m.readings.all(), key=lambda r: (r.recorded_at, r.pk))) for m in all_meters}
    expected = {meter_id: expected_rates(intervals) for meter_id, intervals in per_meter.items()}
    total = sum(len(v) for v in per_meter.values())
    now = timezone.now()

    try:
        from sklearn.ensemble import IsolationForest
    except ImportError:
        IsolationForest = None

    changed = []
    if IsolationForest is not None and total >= MIN_SAMPLES:
        X, owners = [], []
        for meter_id, intervals in per_meter.items():
            X.extend(_features(intervals, expected[meter_id]))
            owners.extend((meter_id, reading, rate, usual) for (reading, rate, _), usual in zip(intervals, expected[meter_id]))
        X, owners = X[-MAX_SAMPLES:], owners[-MAX_SAMPLES:]
        model = IsolationForest(n_estimators=200, contamination="auto", random_state=42).fit(X)
        scores = model.decision_function(X)  # < 0 = atypique
        for (meter_id, reading, rate, usual), score in zip(owners, scores):
            if meter_id not in targets:
                continue
            reading.anomaly_score = Decimal(str(round(-float(score), 3)))
            reading.is_anomaly = bool(score < 0 and rate >= LEAK_MIN_RATIO * usual)
            reading.model_version, reading.analyzed_at = MODEL_VERSION, now
            changed.append(reading)
        version = MODEL_VERSION
    else:
        for meter_id in targets:
            for reading, _rate, _days in per_meter.get(meter_id, []):
                rule_flag(reading, save=False, now=now)
                changed.append(reading)
        version = RULE_VERSION

    MeterReading.objects.bulk_update(changed, ["anomaly_score", "is_anomaly", "model_version", "analyzed_at"], batch_size=500)
    opened = _open_incidents({meter_id: (per_meter[meter_id], expected[meter_id])
                              for meter_id in targets if per_meter.get(meter_id)})
    return {"version": version, "analyzed": len(changed), "anomalies": sum(1 for r in changed if r.is_anomaly),
            "incidents_opened": opened}


def _open_incidents(per_meter) -> int:
    """Ouvre un incident quand le DERNIER relevé d'un compteur est signalé.

    Les anciens relevés signalés restent visibles sur la fiche du compteur, mais n'ouvrent pas
    d'incident aujourd'hui : seule la situation actuelle demande une intervention.
    """
    from quality_leaks.services import open_leak_incident

    opened = 0
    for intervals, expected in per_meter.values():
        reading, rate, _days = intervals[-1]
        if reading.is_anomaly:
            opened += open_leak_incident(reading, rate, expected[-1]) is not None
    return opened


def rule_flag(reading, window=3, threshold=Decimal("1.4"), save=True, now=None) -> bool:
    """Règle simple : consommation de l'intervalle > threshold × moyenne des `window` précédents."""
    volume = reading.calculate_volume()
    if volume is None:
        return False
    previous = list(reading.meter.readings.filter(recorded_at__lt=reading.recorded_at).order_by("-recorded_at")[:window + 1])
    volumes = [v for v in (r.calculate_volume() for r in previous) if v is not None and v >= 0]
    average = sum(volumes, Decimal("0")) / len(volumes) if volumes else Decimal("0")
    score = (volume / average) if average else Decimal("0")
    reading.anomaly_score = score.quantize(Decimal("0.001"))
    reading.is_anomaly = bool(average and score > Decimal(str(threshold)))
    reading.model_version, reading.analyzed_at = RULE_VERSION, now or timezone.now()
    if save and reading.pk:
        reading.save(update_fields=["anomaly_score", "is_anomaly", "model_version", "analyzed_at"])
    return reading.is_anomaly
