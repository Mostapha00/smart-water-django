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
    help = "Trains the Random Forest and LightGBM, then recalculates risks, forecasts and anomalies."

    def add_arguments(self, parser):
        parser.add_argument("--predict-only", action="store_true", help="Recalculates the predictions without retraining.")

    def handle(self, *args, **opts):
        report = ml_pipeline.run(predict_only=opts["predict_only"])
        for step in report["steps"]:
            style = self.style.SUCCESS if step["ok"] else self.style.WARNING
            self.stdout.write(style(f"{step['label']}: {step['message']}"))
            for line in step["details"]:
                self.stdout.write(f"  {line}")
            if step["warning"]:
                self.stdout.write(self.style.WARNING(f"  {step['warning']}"))
        self.stdout.write(f"Failure risk recalculated: {self._fmt(report['risk_versions']) or 'no equipment'}")
        self.stdout.write(f"Forecasts recalculated: {self._fmt(report['forecast_versions']) or 'no meter with 2 readings'}")
        a = report["anomalies"]
        self.stdout.write(f"Anomalies ({a['version']}): {a['anomalies']} reading(s) flagged out of {a['analyzed']}, "
                          f"{a['incidents_opened']} leak incident(s) opened")
        self.stdout.write(self.style.SUCCESS("Done."))

    @staticmethod
    def _fmt(counter):
        return ", ".join(f"{n} × {v}" for v, n in sorted(counter.items()))
