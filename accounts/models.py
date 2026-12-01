"""
Profils utilisateurs partagés par les 4 modules (classe « User » du diagramme UML).

⚠️ Modèles PARTAGÉS : toute modification se décide avec toute l'équipe,
car MaintenanceWork, LeakIncident, WaterSavingsProject et WaterAuditReport en dépendent.

La connexion utilise le User standard de Django ; chaque profil peut y être relié
par le champ `account` (optionnel, pour garder des profils sans compte de connexion).
"""
from django.conf import settings
from django.db import models


class UserProfile(models.Model):
    """Classe abstraite « User » du diagramme : champs communs à tous les profils."""

    account = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="%(class)s_profile",
        verbose_name="login account",
    )
    name = models.CharField("last name", max_length=100)
    first_name = models.CharField("first name", max_length=100)
    email = models.EmailField("email", unique=True)
    phone = models.CharField("phone", max_length=20, blank=True)
    active = models.BooleanField("active", default=True)
    created_at = models.DateTimeField("created on", auto_now_add=True)

    class Meta:
        abstract = True
        ordering = ["name", "first_name"]

    def display_identity(self) -> str:
        return f"{self.first_name} {self.name}".strip()

    def __str__(self) -> str:
        return self.display_identity()


class NetworkTechnician(UserProfile):
    """Technicien réseau : maintenance et diagnostic."""

    staff_id = models.CharField("staff ID", max_length=30, unique=True)
    specialty = models.CharField("specialty", max_length=100, blank=True)

    class Meta(UserProfile.Meta):
        verbose_name = "network technician"
        verbose_name_plural = "network technicians"

    def schedule_maintenance(self, equipment, scheduled_at, maintenance_type="preventive", summary=""):
        """Crée une intervention pour ce technicien sur une canalisation ou une pompe."""
        from infrastructure.models import MaintenanceWork, WaterPipe, WaterPump

        work = MaintenanceWork(
            technician=self,
            pipe=equipment if isinstance(equipment, WaterPipe) else None,
            pump=equipment if isinstance(equipment, WaterPump) else None,
            scheduled_at=scheduled_at,
            maintenance_type=maintenance_type,
            work_summary=summary,
        )
        work.full_clean()
        work.save()
        return work


class AuditManager(UserProfile):
    """Gestionnaire responsible for network and quality review."""

    staff_id = models.CharField("staff ID", max_length=30, unique=True)
    organization = models.CharField("organization", max_length=150, blank=True)

    class Meta(UserProfile.Meta):
        verbose_name = "audit manager"
        verbose_name_plural = "audit managers"
