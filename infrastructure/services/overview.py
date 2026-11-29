"""
Vue d'ensemble de l'infrastructure pour les administrateurs : tous les sites, zones, équipements,
compteurs et interventions ouvertes, avec leurs détails, en un nombre fixe de requêtes.

equipment_rows() est partagé par la page et par l'export CSV, avec les mêmes filtres.
"""
from __future__ import annotations

from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Max, Q
from django.utils import timezone

from ..models import MaintenanceWork, Site, WaterPipe, WaterPump, WaterZone, HydraulicEquipment

HIGH, MEDIUM = Decimal("0.6"), Decimal("0.3")
RISK_LEVELS = [("eleve", "Élevé (≥ 60 %)"), ("moyen", "Moyen (30–60 %)"), ("faible", "Faible (< 30 %)"), ("non_calcule", "Non calculé")]
KINDS = [("pipe", "Canalisations"), ("pump", "Pompes")]
SORTS = [("risque", "Risque décroissant"), ("reference", "Référence"), ("age", "Plus anciens d'abord"),
         ("cout", "Coût de remplacement"), ("site", "Site puis zone")]
STATUS_COLORS = {"en_service": "green", "a_surveiller": "amber", "en_panne": "red", "hors_service": ""}


def _num(value) -> str:
    """380.00 -> « 380 », 1.50 -> « 1,5 » (écriture française, sans zéros inutiles)."""
    text = f"{value:f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text.replace(".", ",")


def risk_level(risk) -> str:
    if risk is None:
        return "non_calcule"
    return "eleve" if risk >= HIGH else "moyen" if risk >= MEDIUM else "faible"


def _all_equipment():
    out = []
    for model in (WaterPipe, WaterPump):
        out += list(model.objects.select_related("zone__site").annotate(
            last_work=Max("maintenance_works__scheduled_at"),
            open_works=Count("maintenance_works", filter=Q(maintenance_works__completed_at__isnull=True)),
        ))
    return out


def clean_filters(params) -> dict:
    """Filtres de la requête GET, limités aux valeurs connues (une valeur inconnue est ignorée)."""
    site = params.get("site", "")
    return {
        "site": site if site.isdigit() else "",
        "kind": params.get("type", "") if params.get("type") in dict(KINDS) else "",
        "status": params.get("statut", "") if params.get("statut") in HydraulicEquipment.Status.values else "",
        "risk": params.get("risque", "") if params.get("risque") in dict(RISK_LEVELS) else "",
        "q": params.get("q", "").strip()[:60],
        "sort": params.get("tri", "") if params.get("tri") in dict(SORTS) else "risque",
    }


def equipment_rows(filters: dict) -> list[dict]:
    rows = []
    for eq in _all_equipment():
        if filters["site"] and str(eq.zone.site_id) != filters["site"]:
            continue
        if filters["kind"] and eq.kind != filters["kind"]:
            continue
        if filters["status"] and eq.status != filters["status"]:
            continue
        level = risk_level(eq.failure_risk_30d)
        if filters["risk"] and level != filters["risk"]:
            continue
        if eq.kind == "pipe":
            specs = f"{eq.material} · {_num(eq.length_m)} m · Ø {eq.diameter_mm} mm" + (" · arrivée" if eq.is_main_supply else "")
        else:
            specs = f"{_num(eq.power_kw)} kW · {_num(eq.rated_flow_m3_h)} m³/h" + (f" · rendement {_num(eq.efficiency_pct)} %" if eq.efficiency_pct else "")
        q = filters["q"].lower()
        if q and q not in " ".join([eq.reference, eq.zone.code, eq.zone.name, eq.zone.site.name, specs]).lower():
            continue
        age = eq.age_years
        rows.append({
            "eq": eq, "kind_label": "Canalisation" if eq.kind == "pipe" else "Pompe", "specs": specs,
            "site": eq.zone.site, "zone": eq.zone, "age": round(age, 1) if age is not None else None,
            "status_color": STATUS_COLORS.get(eq.status, ""), "risk_level": level,
            "risk_pct": None if eq.failure_risk_30d is None else int(round(eq.failure_risk_30d * 100)),
            "replacement_cost": eq.estimate_replacement_cost(), "last_work": eq.last_work, "open_works": eq.open_works,
        })
    keys = {
        "risque": lambda r: (r["eq"].failure_risk_30d is None, -(r["eq"].failure_risk_30d or 0), r["eq"].reference),
        "reference": lambda r: r["eq"].reference,
        "age": lambda r: (r["age"] is None, -(r["age"] or 0)),
        "cout": lambda r: -r["replacement_cost"],
        "site": lambda r: (r["site"].code, r["zone"].code, r["eq"].reference),
    }
    return sorted(rows, key=keys[filters["sort"]])


def meter_rows() -> list[dict]:
    from consumption.models import WaterMeter
    from quality_leaks.services import open_incidents_for

    meters = WaterMeter.objects.select_related("zone__site").annotate(
        reading_count=Count("readings", distinct=True),
        anomaly_count=Count("readings", filter=Q(readings__is_anomaly=True), distinct=True),
        last_reading_at=Max("readings__recorded_at"),
    ).order_by("zone__site__code", "serial_number")
    rows = []
    for m in meters:
        last = m.readings.order_by("-recorded_at", "-pk").first() if m.reading_count else None
        rows.append({"meter": m, "last": last, "incident": open_incidents_for(m).first()})
    return rows


def site_rows(equipment: list[dict], meters: list[dict], open_works) -> list[dict]:
    from .integration import open_incidents_for_site

    now = timezone.now()
    sites = Site.objects.annotate(zone_count=Count("zones", distinct=True)).order_by("code")
    rows = []
    for site in sites:
        eq = [r for r in equipment if r["site"].pk == site.pk]
        pipes = [r["eq"] for r in eq if r["eq"].kind == "pipe"]
        balance = site.calculate_water_balance(now - timedelta(days=90), now)
        rows.append({
            "site": site,
            "pipes": len(pipes),
            "pipe_length_m": sum((p.length_m for p in pipes), Decimal("0")),
            "pumps": len(eq) - len(pipes),
            "meters": sum(1 for m in meters if m["meter"].zone.site_id == site.pk),
            "problems": sum(1 for r in eq if r["eq"].status in ("a_surveiller", "en_panne")),
            "high_risk": sum(1 for r in eq if r["risk_level"] == "eleve"),
            "open_works": sum(1 for w in open_works if w.target and w.target.zone.site_id == site.pk),
            "incidents": len(open_incidents_for_site(site)),
            "consumption_90d": balance["total_m3"] if balance["covered_from"] else None,  # None : aucun relevé récent
            "replacement_value": sum((r["replacement_cost"] for r in eq), Decimal("0")),
        })
    return rows


def build(filters: dict) -> dict:
    from quality_leaks.models import LeakIncident

    everything = equipment_rows({**filters, "site": "", "kind": "", "status": "", "risk": "", "q": "", "sort": "reference"})
    meters = meter_rows()
    open_works = list(MaintenanceWork.objects.filter(completed_at__isnull=True)
                      .select_related("pipe__zone__site", "pump__zone__site", "technician").order_by("scheduled_at"))
    total = len(everything)
    by_status = []
    for value, label in HydraulicEquipment.Status.choices:
        n = sum(1 for r in everything if r["eq"].status == value)
        by_status.append({"value": value, "label": label, "n": n, "color": STATUS_COLORS[value],
                          "pct": round(100 * n / total, 1) if total else 0})
    by_risk = []
    for value, label in RISK_LEVELS:
        n = sum(1 for r in everything if r["risk_level"] == value)
        by_risk.append({"value": value, "label": label, "n": n, "pct": round(100 * n / total, 1) if total else 0})
    pipes = [r["eq"] for r in everything if r["eq"].kind == "pipe"]
    pumps = [r["eq"] for r in everything if r["eq"].kind == "pump"]
    return {
        "filters": filters,
        "sites": site_rows(everything, meters, open_works),
        "equipment": equipment_rows(filters),
        "equipment_total": total,
        "meters": meters,
        "open_works": open_works,
        "by_status": by_status,
        "by_risk": by_risk,
        "totals": {
            "sites": Site.objects.count(),
            "zones": WaterZone.objects.count(),
            "pipes": len(pipes),
            "pipe_km": sum((p.length_m for p in pipes), Decimal("0")) / 1000,
            "pumps": len(pumps),
            "pump_kw": sum((p.power_kw for p in pumps), Decimal("0")),
            "meters": len(meters),
            "active_meters": sum(1 for m in meters if m["meter"].active),
            "replacement_value": sum((r["replacement_cost"] for r in everything), Decimal("0")),
            "high_risk": sum(1 for r in everything if r["risk_level"] == "eleve"),
            "problems": sum(1 for r in everything if r["eq"].status in ("a_surveiller", "en_panne")),
            "open_works": len(open_works),
            "incidents": LeakIncident.objects.filter(status="investigation").count(),
        },
        "site_choices": Site.objects.order_by("code").values_list("pk", "name"),
        "kind_choices": KINDS,
        "status_choices": HydraulicEquipment.Status.choices,
        "risk_choices": RISK_LEVELS,
        "sort_choices": SORTS,
        "filtered": any(filters[k] for k in ("site", "kind", "status", "risk", "q")),
    }


CSV_HEADER = ["Référence", "Type", "Site", "Zone", "Caractéristiques", "Installation", "Âge (ans)", "Statut",
              "Risque 30 j (%)", "Origine du risque", "Dernière intervention", "Interventions ouvertes", "Coût de remplacement (TND)"]


def csv_row(r: dict) -> list:
    eq = r["eq"]
    return [eq.reference, r["kind_label"], r["site"].name, f"{r['zone'].code} · {r['zone'].name}", r["specs"],
            eq.installation_date.isoformat() if eq.installation_date else "", "" if r["age"] is None else r["age"],
            eq.get_status_display(), "" if r["risk_pct"] is None else r["risk_pct"], eq.model_version,
            timezone.localtime(r["last_work"]).strftime("%Y-%m-%d") if r["last_work"] else "", r["open_works"],
            r["replacement_cost"]]
