"""
Historique d'interventions SIMULÉ pour la démonstration (utilisé par seed_tekup).

Sans historique, le Random Forest de risque de panne n'a rien à apprendre. Ce module crée trois ans
d'interventions plausibles, toujours les mêmes (tirage à graine fixe), datées par rapport à aujourd'hui.
Ce ne sont PAS des données réelles : les règles de la simulation sont des ordres de grandeur.

- Chaque mois, un équipement tombe en panne avec une probabilité qui augmente avec son âge
  (× 2,5 environ tous les 10 ans au-delà de 15 ans) et, pour les canalisations, selon la matière
  (acier galvanisé > fonte > PVC > PEHD).
- Après une panne, une nouvelle panne est 3 fois plus probable pendant 4 mois (réparation provisoire,
  défaut voisin) : les pannes arrivent souvent en série.
- Environ deux pompes sur trois ont un entretien préventif tous les 6 mois ; il divise par deux le risque
  de panne pendant les 6 mois qui suivent. Les autres pompes ne sont réparées qu'en cas de panne.
- La probabilité est plafonnée à 25 % par mois, même pour l'équipement le plus usé.
"""
from __future__ import annotations

import math
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.utils import timezone

MONTHS = 36
MATERIAL_FACTOR = {"galvanized steel": 1.8, "cast iron": 1.4, "pvc": 1.0, "hdpe": 0.6,
                   "acier galvanisé": 1.8, "fonte": 1.4, "pehd": 0.6}  # anciens noms français
PIPE_BASE, PUMP_BASE = 0.035, 0.045   # probabilité mensuelle d'une panne à 15 ans (réseau ancien très sollicité)
AGEING = 0.09                         # e^(0,09 × 10) ≈ 2,5 : × 2,5 tous les 10 ans
REPEAT_FACTOR, REPEAT_MONTHS = 3.0, 4
SERVICED_SHARE, SERVICE_EVERY, SERVICE_FACTOR = 0.65, 6, 0.5
MAX_MONTHLY = 0.25                    # au plus une panne tous les 4 mois en moyenne, même pour le pire équipement
MARK = " (simulated history)"

PIPE_REPAIRS = [
    ("Leak on a fitting: seal replaced.", 250, 600),
    ("Crack on the section: repair clamp fitted.", 400, 900),
    ("Break after a pressure surge: 2 m section replaced.", 900, 2200),
    ("Seepage at an isolation valve: gland repacked.", 200, 450),
]
PUMP_REPAIRS = [
    ("Leaking mechanical seal: replaced.", 300, 650),
    ("Noisy bearings: replaced.", 350, 700),
    ("Motor tripping: capacitor and contactor replaced.", 250, 550),
    ("Stuck check valve: cleaned, then replaced.", 150, 400),
]
PREVENTIVE = "Six-monthly preventive servicing: greasing, motor current and surge-tank checks."


def monthly_failure_probability(eq, age_years: float, months_since_failure: int | None, serviced_recently=False) -> float:
    if eq.kind == "pump":
        p = PUMP_BASE
    else:
        p = PIPE_BASE * MATERIAL_FACTOR.get((eq.material or "").strip().lower(), 1.0)
    p *= math.exp(AGEING * (age_years - 15))
    if months_since_failure is not None and months_since_failure < REPEAT_MONTHS:
        p *= REPEAT_FACTOR
    if serviced_recently:
        p *= SERVICE_FACTOR
    return min(p, MAX_MONTHLY)


def simulate(equipment, pipe_technician, pump_technician, seed: int = 42, today=None) -> list:
    """Crée les interventions simulées (passées, toutes clôturées) et les renvoie."""
    from infrastructure.models import MaintenanceWork

    rng = random.Random(seed)
    today = today or timezone.localdate()
    start = today - timedelta(days=30 * MONTHS)
    created = []
    for eq in sorted(equipment, key=lambda e: e.reference):
        tech = pump_technician if eq.kind == "pump" else pipe_technician
        target = {"pump": eq} if eq.kind == "pump" else {"pipe": eq}
        last_failure = last_service = last_summary = None
        serviced = eq.kind == "pump" and rng.random() < SERVICED_SHARE
        for month in range(MONTHS):
            day = start + timedelta(days=30 * month + rng.randint(0, 27))
            if day >= today - timedelta(days=10):
                break
            if eq.installation_date and day <= eq.installation_date:
                continue
            age = (day - eq.installation_date).days / 365.25 if eq.installation_date else 15.0
            if serviced and month % SERVICE_EVERY == 3:
                created.append(_work(MaintenanceWork, tech, target, "preventive", day, PREVENTIVE, rng, 120, 260))
                last_service = month
            since = None if last_failure is None else month - last_failure
            recent_service = last_service is not None and month - last_service < SERVICE_EVERY
            if rng.random() < monthly_failure_probability(eq, age, since, recent_service):
                repairs = [r for r in (PUMP_REPAIRS if eq.kind == "pump" else PIPE_REPAIRS) if r[0] != last_summary]
                summary, low, high = rng.choice(repairs)  # jamais deux fois de suite la même réparation
                created.append(_work(MaintenanceWork, tech, target, "corrective", day, summary, rng, low, high))
                last_failure, last_summary = month, summary
    return created


def _work(model, tech, target, kind, day, summary, rng, low, high):
    start = timezone.make_aware(datetime.combine(day, time(8 + rng.randint(0, 3), 0)))
    return model.objects.create(
        technician=tech, maintenance_type=kind, scheduled_at=start,
        completed_at=start + timedelta(hours=rng.randint(3, 30)),
        cost_tnd=Decimal(rng.randrange(low, high, 10)), work_summary=summary + MARK, **target)
