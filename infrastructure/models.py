"""
Infrastructure app (Eya): sites, zones, pipes, pumps and maintenance work orders.

Classes in the class diagram: Site, WaterZone, HydraulicEquipment (abstract),
WaterPipe, WaterPump, MaintenanceWork.

Relations :
- Site 1 *-- 1..* WaterZone           (composition : supprimer un site supprime ses zones)
- WaterZone 1 o-- 0..* équipement      (agrégation : un équipement peut changer de zone)
- MaintenanceWork vise EXACTEMENT UNE cible : une canalisation OU une pompe (XOR)
"""
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

GOVERNORATES = [
    "Ariana", "Béja", "Ben Arous", "Bizerte", "Gabès", "Gafsa", "Jendouba", "Kairouan",
    "Kasserine", "Kébili", "Le Kef", "Mahdia", "La Manouba", "Médenine", "Monastir", "Nabeul",
    "Sfax", "Sidi Bouzid", "Siliana", "Sousse", "Tataouine", "Tozeur", "Tunis", "Zaghouan",
]


class Site(models.Model):
    class SiteType(models.TextChoices):
        SCHOOL = "ecole", "School"
        FACTORY = "usine", "Factory"
        ADMINISTRATION = "administration", "Administrative building"
        HOSPITAL = "sante", "Healthcare facility"
        OTHER = "autre", "Other"

    code = models.CharField("code", max_length=30, unique=True)
    name = models.CharField("name", max_length=150)
    site_type = models.CharField("type", max_length=20, choices=SiteType.choices, default=SiteType.SCHOOL)
    governorate = models.CharField("governorate", max_length=30, choices=[(g, g) for g in GOVERNORATES])
    address = models.TextField("address", blank=True)
    created_at = models.DateTimeField("created on", auto_now_add=True)

    class Meta:
        ordering = ["code"]
        verbose_name = "site"

    def __str__(self):
        return f"{self.code} · {self.name}"

    def get_absolute_url(self):
        return reverse("infrastructure:site_detail", args=[self.pk])

    def validate_structure(self) -> None:
        """Un site doit contenir au moins une zone (multiplicité 1..*)."""
        if not self.zones.exists():
            raise ValidationError("A site must contain at least one hydraulic zone.")

    def equipment(self):
        """Toutes les canalisations et pompes du site (pratique pour les vues)."""
        pipes = list(WaterPipe.objects.filter(zone__site=self).select_related("zone"))
        pumps = list(WaterPump.objects.filter(zone__site=self).select_related("zone"))
        return pipes + pumps

    def calculate_water_balance(self, start, end) -> dict:
        """
        Bilan hydrique du site entre deux instants, d'après les relevés réels des compteurs (sans interpolation).

        Renvoie {"total_m3", "zones": [{"zone", "volume_m3", "meters": [...]}], "unmetered_zones": [...],
        "covered_from", "covered_to", "losses_m3"}. Chaque compteur utilise le dernier relevé avant chaque
        borne : les dates réellement couvertes sont indiquées.

        Les PERTES (eau entrée − eau comptée) demandent un compteur général d'arrivée, absent du modèle :
        losses_m3 vaut donc None. Les zones sans compteur sont listées : leur consommation n'est pas mesurée.
        """
        from django.apps import apps

        WaterMeter = apps.get_model("consumption", "WaterMeter")
        zones, unmetered, total = [], [], Decimal("0")
        covered = []
        for zone in self.zones.all().order_by("code"):
            meters = list(WaterMeter.objects.filter(zone=zone, active=True))
            if not meters:
                unmetered.append(zone)
                continue
            rows, zone_total = [], Decimal("0")
            for meter in meters:
                result = meter.volume_between(start, end)
                if result is None:
                    rows.append({"meter": meter, "volume_m3": None})
                    continue
                volume, first, last = result
                zone_total += volume
                covered += [first.recorded_at, last.recorded_at]
                rows.append({"meter": meter, "volume_m3": volume, "from": first.recorded_at, "to": last.recorded_at})
            total += zone_total
            zones.append({"zone": zone, "volume_m3": zone_total, "meters": rows})
        return {"start": start, "end": end, "total_m3": total, "zones": zones, "unmetered_zones": unmetered,
                "covered_from": min(covered) if covered else None, "covered_to": max(covered) if covered else None,
                "losses_m3": None}


class WaterZone(models.Model):
    class DisplayKind(models.TextChoices):
        BUILDING = "building", "Building"
        GARDEN = "garden", "Outdoor area"

    site = models.ForeignKey(Site, on_delete=models.CASCADE, related_name="zones", verbose_name="site")
    code = models.CharField("code", max_length=30)
    name = models.CharField("name", max_length=150)
    usage = models.CharField("usage", max_length=100, blank=True)
    service_pressure_bar = models.DecimalField(
        "service pressure (bar)", max_digits=5, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0"))],
    )
    # Champs d'affichage pour la maquette 3D (extension du diagramme de classes)
    display_kind = models.CharField("3D shape", max_length=20, choices=DisplayKind.choices, default=DisplayKind.BUILDING)
    floors = models.PositiveSmallIntegerField("floors (3D)", default=1, validators=[MinValueValidator(1), MaxValueValidator(6)])
    pos_x = models.DecimalField("position X (3D)", max_digits=6, decimal_places=2, null=True, blank=True)
    pos_y = models.DecimalField("position Y (3D)", max_digits=6, decimal_places=2, null=True, blank=True)

    class Meta:
        ordering = ["site", "code"]
        verbose_name = "hydraulic zone"
        verbose_name_plural = "hydraulic zones"
        constraints = [models.UniqueConstraint(fields=["site", "code"], name="unique_zone_code_per_site")]

    def __str__(self):
        return f"{self.code} · {self.name}"

    def get_absolute_url(self):
        return reverse("infrastructure:site_detail", args=[self.site_id]) + f"#zone-{self.pk}"

    def validate_meter_coverage(self) -> None:
        """Une zone doit avoir au moins un compteur (WaterMeter du module consumption)."""
        from .services.integration import meters_for_zone

        meters = meters_for_zone(self)
        if meters is None:
            return  # module consumption pas encore implémenté : rien à vérifier
        if not meters:
            raise ValidationError(f"Zone {self} has no water meter.")


class HydraulicEquipment(models.Model):
    """Classe abstraite : champs communs aux canalisations et aux pompes."""

    class Status(models.TextChoices):
        IN_SERVICE = "en_service", "In service"
        WATCH = "a_surveiller", "Under watch"
        BROKEN = "en_panne", "Broken down"
        RETIRED = "hors_service", "Out of service"

    zone = models.ForeignKey(WaterZone, on_delete=models.PROTECT, related_name="%(class)ss", verbose_name="zone")
    reference = models.CharField("reference", max_length=40, unique=True)
    installation_date = models.DateField("installation date", null=True, blank=True)
    status = models.CharField("status", max_length=20, choices=Status.choices, default=Status.IN_SERVICE)
    # Sortie IA, toujours stockée avec la version du modèle et la date de calcul
    failure_risk_30d = models.DecimalField(
        "30-day failure risk", max_digits=4, decimal_places=3, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("1"))],
    )
    model_version = models.CharField("model version", max_length=40, blank=True)
    predicted_at = models.DateTimeField("predicted on", null=True, blank=True)

    kind = ""  # "pipe" ou "pump", défini dans les sous-classes

    class Meta:
        abstract = True
        ordering = ["reference"]

    def __str__(self):
        return self.reference

    @property
    def age_years(self) -> float | None:
        if not self.installation_date:
            return None
        return (timezone.localdate() - self.installation_date).days / 365.25

    def works(self):
        return self.maintenance_works.all()

    def predict_failure_30d(self, save: bool = True) -> Decimal:
        """Calcule le risque de panne à 30 jours et l'enregistre avec la version du modèle."""
        from .services.risk import predict

        risk, version = predict(self)
        self.failure_risk_30d = Decimal(str(round(risk, 3)))
        self.model_version = version
        self.predicted_at = timezone.now()
        if save:
            self.save(update_fields=["failure_risk_30d", "model_version", "predicted_at"])
        return self.failure_risk_30d

    def estimate_replacement_cost(self) -> Decimal:
        raise NotImplementedError  # redéfinie dans WaterPipe et WaterPump (polymorphisme)


class WaterPipe(HydraulicEquipment):
    material = models.CharField("material", max_length=50)
    length_m = models.DecimalField("length (m)", max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    diameter_mm = models.PositiveIntegerField("diameter (mm)", validators=[MinValueValidator(10)])
    is_main_supply = models.BooleanField(
        "main supply pipe", default=False,
        help_text="Pipe coming from the SONEDE connection (drawn from the site entrance in the 3D view).",
    )

    kind = "pipe"

    class Meta(HydraulicEquipment.Meta):
        verbose_name = "pipe"

    def get_absolute_url(self):
        return reverse("infrastructure:pipe_detail", args=[self.pk])

    def estimate_replacement_cost(self) -> Decimal:
        """Coût ≈ longueur × (prix matière au mètre, proportionnel au diamètre + pose)."""
        costs = settings.AQUAMIND_REPLACEMENT_COSTS
        per_m_100 = costs["pipe_tnd_per_m_per_100mm"]
        unit = Decimal(str(per_m_100.get(self.material, per_m_100["default"])))
        material_per_m = unit * Decimal(self.diameter_mm) / Decimal(100)
        install_per_m = Decimal(str(costs["pipe_install_tnd_per_m"]))
        return (self.length_m * (material_per_m + install_per_m)).quantize(Decimal("1"))


class WaterPump(HydraulicEquipment):
    power_kw = models.DecimalField("power (kW)", max_digits=7, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    rated_flow_m3_h = models.DecimalField("rated flow (m³/h)", max_digits=8, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    efficiency_pct = models.DecimalField(
        "efficiency (%)", max_digits=5, decimal_places=2, null=True, blank=True,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )

    kind = "pump"

    class Meta(HydraulicEquipment.Meta):
        verbose_name = "pump"

    def get_absolute_url(self):
        return reverse("infrastructure:pump_detail", args=[self.pk])

    def estimate_replacement_cost(self) -> Decimal:
        """Coût ≈ partie fixe + prix au kW."""
        costs = settings.AQUAMIND_REPLACEMENT_COSTS
        return (Decimal(str(costs["pump_fixed_tnd"])) + self.power_kw * Decimal(str(costs["pump_tnd_per_kw"]))).quantize(Decimal("1"))


class MaintenanceWork(models.Model):
    class MaintenanceType(models.TextChoices):
        PREVENTIVE = "preventive", "Preventive"
        CORRECTIVE = "corrective", "Corrective"

    technician = models.ForeignKey(
        "accounts.NetworkTechnician", on_delete=models.PROTECT, related_name="maintenance_works", verbose_name="technician",
    )
    pipe = models.ForeignKey(WaterPipe, on_delete=models.CASCADE, null=True, blank=True, related_name="maintenance_works", verbose_name="pipe")
    pump = models.ForeignKey(WaterPump, on_delete=models.CASCADE, null=True, blank=True, related_name="maintenance_works", verbose_name="pump")
    scheduled_at = models.DateTimeField("scheduled on")
    completed_at = models.DateTimeField("completed on", null=True, blank=True)
    maintenance_type = models.CharField("type", max_length=20, choices=MaintenanceType.choices, default=MaintenanceType.PREVENTIVE)
    cost_tnd = models.DecimalField("cost (TND)", max_digits=10, decimal_places=3, null=True, blank=True, validators=[MinValueValidator(Decimal("0"))])
    work_summary = models.TextField("work summary", blank=True)

    class Meta:
        ordering = ["-scheduled_at"]
        verbose_name = "maintenance work order"
        verbose_name_plural = "maintenance work orders"
        constraints = [
            models.CheckConstraint(
                condition=(Q(pipe__isnull=False, pump__isnull=True) | Q(pipe__isnull=True, pump__isnull=False)),
                name="maintenance_exactly_one_target",
                violation_error_message="A work order targets exactly one item: a pipe OR a pump.",
            ),
            models.CheckConstraint(
                condition=Q(completed_at__isnull=True) | Q(completed_at__gte=models.F("scheduled_at")),
                name="maintenance_completed_after_scheduled",
                violation_error_message="The completion date cannot be before the scheduled date.",
            ),
        ]

    def __str__(self):
        return f"{self.reference} · {self.target}"

    @property
    def reference(self) -> str:
        return f"MW-{self.pk:04d}" if self.pk else "MW-new"

    @property
    def target(self):
        return self.pipe or self.pump

    @property
    def is_open(self) -> bool:
        return self.completed_at is None

    def get_absolute_url(self):
        return reverse("infrastructure:work_detail", args=[self.pk])

    def close_work(self, completed_at=None, cost_tnd=None, summary=None, back_in_service=True) -> None:
        """Clôture l'intervention ; une intervention corrective remet l'équipement en service."""
        if not self.is_open:
            raise ValidationError("This work order is already closed.")
        self.completed_at = completed_at or timezone.now()
        if self.completed_at < self.scheduled_at:
            self.completed_at = self.scheduled_at
        if cost_tnd is not None:
            self.cost_tnd = cost_tnd
        if summary:
            self.work_summary = summary
        self.save()
        target = self.target
        if back_in_service and self.maintenance_type == self.MaintenanceType.CORRECTIVE and target.status != target.Status.RETIRED:
            target.status = target.Status.IN_SERVICE
            target.save(update_fields=["status"])
