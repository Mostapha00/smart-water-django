"""
Charge le site « Technopole El Ghazala — secteur TEK-UP » (Raoued, Ariana).

    python manage.py seed_tekup            # crée ou met à jour le site
    python manage.py seed_tekup --reset    # supprime le site puis le recrée

Emplacement et voisinage des bâtiments : OpenStreetMap (TEK-UP, ESPRIT, Sup'Com,
cité universitaire, Pépinière / E1-E3, ST, Tunisie Télécom, Olympico, bureaux de
Chotrana II). Toutes les données hydrauliques sont des ESTIMATIONS faites pour la
démonstration, pas des données SONEDE réelles :

- consommation : effectif estimé × dotation (≈ 20 L/étudiant/jour ouvré,
  ≈ 15 L/employé/jour, ≈ 120 L/résident/jour en foyer) + climatisation pour les
  bâtiments techniques + arrosage (≈ 5 mm/jour l'été) pour les terrains ;
- profil saisonnier : vacances universitaires en juillet-août, pic de
  climatisation et d'arrosage l'été ; relevés mensuels de janvier 2024 à
  novembre 2026 (trois étés, pour que les modèles apprennent les saisons) ;
- historique d'interventions : trois ans SIMULÉS (voir _maintenance_history.py),
  pour que le Random Forest ait des pannes passées à apprendre ;
- canalisations : longueurs mesurées à vol d'oiseau sur la carte depuis la
  conduite principale de la technopole, diamètres et matières choisis selon la
  taille du bâtiment et son année de construction (technopole ouverte vers 2000).
"""
import random
from datetime import date, datetime, time, timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from accounts.models import NetworkTechnician
from consumption.models import MeterReading, WaterMeter
from infrastructure.management.commands._maintenance_history import simulate
from infrastructure.models import MaintenanceWork, Site, WaterPipe, WaterPump, WaterZone
from infrastructure.services.integration import incidents_for_site
from quality_leaks.models import LeakIncident, WaterQualityTest
from sustainability.models import ConservationTarget, SustainabilityProject

SITE_CODE = "SIT-ARI-GHZ-01"
P = "GHZ"  # préfixe des références (uniques dans toute la base)

# Profils saisonniers, coefficient par mois de janvier à décembre
PROFILES = {
    "univ":   [1.00, 1.00, 1.00, 0.85, 1.00, 0.80, 0.25, 0.20, 0.90, 1.00, 1.00, 0.80],
    "office": [0.90, 0.90, 0.95, 1.00, 1.05, 1.15, 1.20, 1.10, 1.05, 1.00, 0.95, 0.90],
    "dorm":   [1.00, 1.00, 1.00, 0.90, 1.00, 0.85, 0.30, 0.25, 0.80, 1.00, 1.00, 0.75],
    "cool":   [0.90, 0.90, 0.95, 1.00, 1.10, 1.25, 1.40, 1.40, 1.20, 1.00, 0.95, 0.90],
    "garden": [0.30, 0.30, 0.50, 0.80, 1.20, 1.60, 1.90, 1.90, 1.30, 0.70, 0.40, 0.30],
}
FIRST_READING, LAST_READING = date(2024, 1, 1), date(2026, 11, 1)  # index au 1er de chaque mois
LEAK_MONTH = date(2026, 10, 1)  # octobre 2026 : fuite simulée sur la conduite acier de la cité U (zone Z-06)

# Projets candidats pour l'optimisation sous budget (en plus du remplacement de PIP-07, déjà approuvé).
# nom, type, description, budget (TND), économie (m³/an), gain annuel (TND)
PROJECTS = [
    ("Flow reducers in the TEK-UP and ESPRIT toilets", "low_flow",
     "6 L/min aerators and dual-flush toilets in the toilet blocks.", 9000, 3200, 4000),
    ("Scheduled drip irrigation — Olympico fields", "low_flow",
     "Replace sprinkler irrigation around the fields with timer-controlled drip irrigation.", 7500, 2300, 2900),
    ("Replacing the Sup'Com cast-iron pipe (PIP-06)", "retrofit",
     "Cast-iron pipe from 2001, already repaired: replaced with HDPE DN110.", 19500, 5600, 7000),
    ("Greywater recycling at the student residence", "greywater",
     "Reuse shower water to flush the dormitory toilets.", 24000, 7000, 8700),
    ("Rainwater harvesting — Olympico fields", "rainwater",
     "A 150 m³ tank fed by the changing-room roofs, for irrigation.", 18000, 4100, 5100),
]

# code, nom, usage, pression (bar), forme 3D, étages, pos_x, pos_y, catégorie, m³/mois de base, profil
# Rangée du fond (pos_y = -9) = nord de la carte ; rangée de devant (-1.5) = sud, côté branchement SONEDE.
ZONES = [
    ("Z-01", "TEK-UP", "Classrooms, labs, toilets, cafeteria", "3.2", "building", 5, 9, -9, "commercial", 650, "univ"),
    ("Z-02", "ESPRIT — El Ghazala campus", "Classrooms, toilets, catering", "3.2", "building", 5, 0, -9, "commercial", 1800, "univ"),
    ("Z-03", "Chotrana II offices (Wevioo, Picosoft, ARDIA…)", "Offices, toilets, air conditioning", "3.5", "building", 5, 29, -9, "commercial", 520, "office"),
    ("Z-04", "Chotrana II East private schools", "Classrooms, toilets", "3.0", "building", 3, 50, -9, "commercial", 380, "univ"),
    ("Z-05", "Sup'Com — teaching blocks", "Classrooms, labs, toilets", "2.8", "building", 2, -50, -1.5, "public", 700, "univ"),
    ("Z-06", "Student residence (dormitories, university restaurant)", "Showers, shared kitchen", "2.6", "building", 2, -40, -1.5, "public", 2100, "dorm"),
    ("Z-07", "Incubator & buildings E1–E3", "Offices, toilets", "3.4", "building", 5, -26, -1.5, "commercial", 300, "office"),
    ("Z-08", "ST Tunisia", "Offices, toilets, air conditioning", "3.0", "building", 2, -16, -1.5, "industrial", 480, "office"),
    ("Z-09", "Tunisie Télécom — ICT hub", "Offices, server-room cooling", "3.0", "building", 3, 18, -1.5, "commercial", 360, "cool"),
    ("Z-10", "Olympico Club — sports fields", "Field irrigation, changing rooms", "2.4", "garden", 1, 40, -1.5, "commercial", 900, "garden"),
]

# référence, zone, installation, statut, matière, longueur (m), diamètre (mm), conduite principale
PIPES = [
    ("PIP-00", "Z-02", date(2001, 6, 1), "en_service", "Cast iron", "380", 200, True),
    ("PIP-01", "Z-01", date(2014, 9, 1), "en_service", "HDPE", "210", 90, False),
    ("PIP-02", "Z-01", date(2014, 9, 1), "en_service", "PVC", "85", 50, False),
    ("PIP-03", "Z-02", date(2012, 9, 1), "en_service", "HDPE", "240", 110, False),
    ("PIP-04", "Z-03", date(2016, 3, 15), "en_service", "HDPE", "180", 90, False),
    ("PIP-05", "Z-04", date(2018, 9, 1), "en_service", "HDPE", "260", 75, False),
    ("PIP-06", "Z-05", date(2001, 6, 1), "a_surveiller", "Cast iron", "320", 110, False),
    ("PIP-07", "Z-06", date(2001, 6, 1), "a_surveiller", "Galvanized steel", "290", 90, False),
    ("PIP-08", "Z-06", date(2008, 10, 1), "en_service", "PVC", "120", 63, False),
    ("PIP-09", "Z-07", date(2003, 1, 20), "en_service", "PVC", "140", 75, False),
    ("PIP-10", "Z-08", date(2005, 5, 10), "en_service", "HDPE", "150", 110, False),
    ("PIP-11", "Z-09", date(2004, 2, 1), "en_service", "HDPE", "190", 90, False),
    ("PIP-12", "Z-10", date(2015, 4, 1), "en_service", "HDPE", "230", 63, False),
]

# référence, zone, installation, statut, puissance (kW), débit (m³/h), rendement (%)
PUMPS = [
    ("PMP-01", "Z-01", date(2014, 9, 1), "en_service", "5.5", "18", "72"),
    ("PMP-02", "Z-02", date(2012, 9, 1), "en_service", "7.5", "25", "70"),
    ("PMP-03", "Z-03", date(2016, 3, 15), "en_service", "5.5", "15", "74"),
    ("PMP-04", "Z-05", date(2001, 6, 1), "a_surveiller", "3", "10", "50"),
    ("PMP-05", "Z-06", date(2008, 10, 1), "en_panne", "4", "12", "58"),
    ("PMP-06", "Z-07", date(2003, 1, 20), "a_surveiller", "4", "10", "55"),
    ("PMP-07", "Z-10", date(2015, 4, 1), "en_service", "7.5", "30", "65"),
]


def aware(d: date, hour: int = 9):
    return timezone.make_aware(datetime.combine(d, time(hour, 0)))


def ref(code: str) -> str:
    return f"{P}-{code}"


class Command(BaseCommand):
    help = "Creates the \"El Ghazala Technopark — TEK-UP sector\" site with an estimated infrastructure."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Deletes the site before recreating it.")

    @transaction.atomic
    def handle(self, *args, **opts):
        if opts["reset"]:
            self._delete()

        tarek, _ = NetworkTechnician.objects.update_or_create(
            staff_id="TEC-001",
            defaults={"name": "Ben Salah", "first_name": "Tarek", "email": "tarek.bensalah@example.tn", "specialty": "Network plumbing"},
        )
        sana, _ = NetworkTechnician.objects.update_or_create(
            staff_id="TEC-002",
            defaults={"name": "Jlassi", "first_name": "Sana", "email": "sana.jlassi@example.tn", "specialty": "Pumping"},
        )

        site, _ = Site.objects.update_or_create(
            code=SITE_CODE,
            defaults={"name": "El Ghazala Technopark — TEK-UP sector", "site_type": Site.SiteType.OTHER,
                      "governorate": "Ariana",
                      "address": "Rue de Newton, Technopole El Ghazala / Chotrana II, 2088 Raoued"},
        )

        zones, meta = {}, {}
        for code, name, usage, pressure, kind, floors, x, y, category, base, profile in ZONES:
            zones[code], _ = WaterZone.objects.update_or_create(
                site=site, code=code,
                defaults={"name": name, "usage": usage, "service_pressure_bar": Decimal(pressure),
                          "display_kind": kind, "floors": floors,
                          "pos_x": Decimal(str(x)), "pos_y": Decimal(str(y))},
            )
            meta[code] = (category, base, profile)

        pipes = {}
        for code, zone, inst, status, material, length, diam, main in PIPES:
            WaterPipe.objects.filter(reference=ref(code.replace("PIP-", "CND-"))).update(reference=ref(code))  # former French code
            pipes[code], _ = WaterPipe.objects.update_or_create(
                reference=ref(code),
                defaults={"zone": zones[zone], "installation_date": inst, "status": status, "material": material,
                          "length_m": Decimal(length), "diameter_mm": diam, "is_main_supply": main},
            )
        pumps = {}
        for code, zone, inst, status, power, flow, eff in PUMPS:
            pumps[code], _ = WaterPump.objects.update_or_create(
                reference=ref(code),
                defaults={"zone": zones[zone], "installation_date": inst, "status": status,
                          "power_kw": Decimal(power), "rated_flow_m3_h": Decimal(flow), "efficiency_pct": Decimal(eff)},
            )

        if not (MaintenanceWork.objects.filter(pipe__zone__site=site).exists()
                or MaintenanceWork.objects.filter(pump__zone__site=site).exists()):
            today = timezone.localdate()
            MaintenanceWork.objects.create(
                technician=sana, pump=pumps["PMP-01"], maintenance_type="preventive",
                scheduled_at=aware(date(2026, 3, 12)), completed_at=aware(date(2026, 3, 12), 14),
                cost_tnd=Decimal("350"), work_summary="TEK-UP booster pump overhaul, pressure tank checked.")
            MaintenanceWork.objects.create(
                technician=tarek, pipe=pipes["PIP-06"], maintenance_type="corrective",
                scheduled_at=aware(date(2026, 5, 20)), completed_at=aware(date(2026, 5, 21), 16),
                cost_tnd=Decimal("1250"), work_summary="Cracked sleeve replaced on the Sup'Com pipe.")
            MaintenanceWork.objects.create(
                technician=sana, pump=pumps["PMP-05"], maintenance_type="corrective",
                scheduled_at=aware(today), work_summary="Dormitory booster pump stopped: no shower pressure on the upper floors.")
            # Pannes passées (estimées), datées par rapport à aujourd'hui pour rester dans la fenêtre
            # d'apprentissage du Random Forest (24 derniers mois) : sans elles, trop peu de pannes pour l'entraîner.
            for code, kind, days_ago, cost, summary in [
                ("PIP-07", "pipe", 400, "680", "Leak on a corroded galvanized fitting: 1.5 m section replaced."),
                ("PMP-04", "pump", 300, "420", "Gland leak: mechanical seal replaced."),
                ("PIP-00", "pipe", 220, "1900", "Break on the cast-iron main after a water hammer: repair clamp fitted."),
                ("PMP-06", "pump", 130, "560", "Motor overheating, noisy bearings: bearings replaced."),
            ]:
                day = today - timedelta(days=days_ago)
                target = {"pipe": pipes[code]} if kind == "pipe" else {"pump": pumps[code]}
                MaintenanceWork.objects.create(
                    technician=tarek, maintenance_type="corrective", scheduled_at=aware(day),
                    completed_at=aware(day + timedelta(days=1), 15), cost_tnd=Decimal(cost), work_summary=summary, **target)
            # Trois ans d'interventions simulées (pannes plus fréquentes sur le matériel ancien, entretien des pompes).
            simulate(list(pipes.values()) + list(pumps.values()), tarek, sana, today=today)

        for eq in list(pipes.values()) + list(pumps.values()):
            eq.predict_failure_30d()

        # Compteurs + relevés mensuels estimés (index au 1er de chaque mois, janvier 2024 → novembre 2026)
        rng = random.Random(2088)
        months = []
        day = FIRST_READING
        while day <= LAST_READING:
            months.append(day)
            day = date(day.year + day.month // 12, day.month % 12 + 1, 1)
        meters = {}
        for code, zone in zones.items():
            category, base, profile = meta[code]
            meter, _ = WaterMeter.objects.update_or_create(
                serial_number=f"MTR-{P}-{code[2:]}",
                defaults={"zone": zone, "customer_category": category, "installed_on": date(2020, 1, 15)},
            )
            meters[code] = meter
            index = Decimal(rng.randint(8000, 60000))
            MeterReading.objects.update_or_create(
                meter=meter, recorded_at=aware(months[0]), defaults={"index_m3": index, "source": "estimation"})
            for start, end in zip(months, months[1:]):
                volume = base * PROFILES[profile][start.month - 1] * rng.uniform(0.94, 1.06)
                if code == "Z-06" and start == LEAK_MONTH:
                    volume *= 1.35
                index += Decimal(str(round(volume, 3)))
                MeterReading.objects.update_or_create(
                    meter=meter, recorded_at=aware(end), defaults={"index_m3": index, "source": "estimation"})
            meter.forecast_consumption()

        quality, _ = WaterQualityTest.objects.update_or_create(
            zone=zones["Z-06"], sampled_at=aware(date(2026, 10, 22)),
            defaults={"laboratory": "SONEDE laboratory (estimate)", "ph": Decimal("7.4"),
                      "turbidity_ntu": Decimal("3.8"), "chlorine_mg_l": Decimal("0.18"),
                      "conductivity_us_cm": Decimal("1150")},
        )
        quality.classify_potability()
        WaterQualityTest.objects.update_or_create(
            zone=zones["Z-01"], sampled_at=aware(date(2026, 10, 15)),
            defaults={"laboratory": "SONEDE laboratory (estimate)", "ph": Decimal("7.6"),
                      "turbidity_ntu": Decimal("0.6"), "chlorine_mg_l": Decimal("0.45"),
                      "conductivity_us_cm": Decimal("980")},
        )[0].classify_potability()

        LeakIncident.objects.filter(reference=f"FUI-{P}-001").update(reference=f"LEAK-{P}-001")  # former French reference
        incident, _ = LeakIncident.objects.update_or_create(
            reference=f"LEAK-{P}-001",
            defaults={"meter": meters["Z-06"], "trigger_test": quality, "technician": tarek,
                      "suspected_pipe": pipes["PIP-07"], "status": "investigation", "position_on_pipe": Decimal("0.62"),
                      "description": "October consumption of the dormitories is 35% above the expected profile; "
                                     "low residual chlorine. The 2001 galvanized-steel pipe is suspected.",
                      "trigger_evidence": {"source": "estimation", "excess_volume_pct": 35}},
        )
        incident.assess_incident()

        ConservationTarget.objects.update_or_create(
            site=site, name="2026 reduction — TEK-UP sector",
            defaults={"period_start": date(2026, 1, 1), "period_end": date(2026, 12, 31),
                      "baseline_m3": Decimal("90000"), "target_reduction_percent": Decimal("10"),
                      "department": "Technopark facilities management",
                      "notes": "Baseline estimated from the simulated volumes of the 10 zones."},
        )
        SustainabilityProject.objects.update_or_create(
            site=site, name="Replacing the student residence steel pipe",
            defaults={"project_type": SustainabilityProject.ProjectType.RETROFIT,
                      "description": "Replace PIP-07 (galvanized steel, 2001) with HDPE DN90.",
                      "budget_tnd": Decimal("21500"), "expected_savings_m3": Decimal("6500"),
                      "expected_annual_savings_tnd": Decimal("8100"),
                      "status": SustainabilityProject.Status.APPROVED, "start_date": date(2026, 12, 1)},
        )
        for name, kind, description, budget, savings, annual in PROJECTS:
            SustainabilityProject.objects.update_or_create(
                site=site, name=name,
                defaults={"project_type": kind, "description": description, "budget_tnd": Decimal(budget),
                          "expected_savings_m3": Decimal(savings), "expected_annual_savings_tnd": Decimal(annual),
                          "status": SustainabilityProject.Status.PROPOSED},
            )

        if opts["verbosity"]:
            self.stdout.write(self.style.SUCCESS(
                f"Site ready: {site} — {len(zones)} zones, {len(pipes)} pipes, {len(pumps)} pumps, "
                f"{len(meters)} meters (estimated data)."
            ))

    def _delete(self):
        site = Site.objects.filter(code=SITE_CODE).first()
        if not site:
            return
        LeakIncident.objects.filter(reference__startswith=f"LEAK-{P}-").delete()
        incidents_for_site(site).delete()  # y compris ceux ouverts automatiquement (LI-…) sur les compteurs du site
        WaterQualityTest.objects.filter(zone__site=site).delete()
        MeterReading.objects.filter(meter__zone__site=site).delete()
        WaterMeter.objects.filter(zone__site=site).delete()
        MaintenanceWork.objects.filter(pipe__zone__site=site).delete()
        MaintenanceWork.objects.filter(pump__zone__site=site).delete()
        WaterPipe.objects.filter(zone__site=site).delete()
        WaterPump.objects.filter(zone__site=site).delete()
        site.delete()
        self.stdout.write("Previous site deleted.")
