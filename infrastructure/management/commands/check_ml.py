"""
Vérifie que chaque modèle d'IA fonctionne, sur des cas contrôlés dont la bonne réponse est connue :

    python manage.py check_ml

Ne modifie rien (cas de test créés dans une transaction annulée). Même traitement que le bouton
« Vérifier les modèles » de la page Intelligence artificielle (infrastructure/services/ml_checks.py).
Code de sortie 1 si une vérification échoue : utilisable dans un script ou en intégration continue.
"""
from django.core.management.base import BaseCommand, CommandError

from infrastructure.services import ml_checks

MARKS = {"ok": "+", "fail": "x", "warn": "!", "info": "-"}
LABELS = {"pass": "OK", "fail": "FAILED", "skip": "SKIPPED"}


class Command(BaseCommand):
    help = "Checks every AI model on controlled cases (without changing anything)."

    def handle(self, *args, **opts):
        report = ml_checks.run()
        styles = {"pass": self.style.SUCCESS, "fail": self.style.ERROR, "skip": self.style.WARNING}
        for check in report["checks"]:
            self.stdout.write(styles[check["status"]](f"[{LABELS[check['status']]}] {check['title']}"))
            for level, text in check["lines"]:
                line = f"   {MARKS.get(level, '-')} {text}"
                self.stdout.write(self.style.ERROR(line) if level == "fail" else self.style.WARNING(line) if level == "warn" else line)
        summary = f"{report['passed']} passed, {report['failed']} failed, {report['skipped']} skipped (package missing)."
        if report["failed"]:
            raise CommandError(summary)
        self.stdout.write(self.style.SUCCESS(summary))
