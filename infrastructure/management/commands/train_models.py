"""
Entraîne les modèles d'IA puis recalcule toutes les prédictions :

    python manage.py train_models
    python manage.py train_models --predict-only   # recalcule sans réentraîner

Même traitement que le bouton « Entraîner les modèles » de la page Intelligence artificielle
(infrastructure/services/ml_pipeline.py). À relancer quand les données changent, par exemple chaque nuit.
Les modèles sont enregistrés dans settings.AQUAMIND_ML_DIR (media/ml/, non versionné).
"""
from django.core.management.base import BaseCommand

from infrastructure.services import ml_pipeline


class Command(BaseCommand):
    help = "Entraîne le Random Forest et LightGBM, puis recalcule risques, prévisions et anomalies."

    def add_arguments(self, parser):
        parser.add_argument("--predict-only", action="store_true", help="Recalcule les prédictions sans réentraîner.")

    def handle(self, *args, **opts):
        report = ml_pipeline.run(predict_only=opts["predict_only"])
        for step in report["steps"]:
            style = self.style.SUCCESS if step["ok"] else self.style.WARNING
            self.stdout.write(style(f"{step['label']} : {step['message']}"))
            for line in step["details"]:
                self.stdout.write(f"  {line}")
            if step["warning"]:
                self.stdout.write(self.style.WARNING(f"  {step['warning']}"))
        self.stdout.write(f"Risque de panne recalculé : {self._fmt(report['risk_versions']) or 'aucun équipement'}")
        self.stdout.write(f"Prévisions recalculées : {self._fmt(report['forecast_versions']) or 'aucun compteur avec 2 relevés'}")
        a = report["anomalies"]
        self.stdout.write(f"Anomalies ({a['version']}) : {a['anomalies']} relevé(s) signalé(s) sur {a['analyzed']}, "
                          f"{a['incidents_opened']} incident(s) de fuite ouvert(s)")
        self.stdout.write(self.style.SUCCESS("Terminé."))

    @staticmethod
    def _fmt(counter):
        return ", ".join(f"{n} × {v}" for v, n in sorted(counter.items()))
