"""
Badge qui indique d'où vient une prédiction : modèle d'IA entraîné, solveur, ou simple règle.

    {% load aquamind_ml %}
    {% ml_badge eq.model_version %}

Vert « Modèle IA » : Random Forest, LightGBM, Isolation Forest ou solveur PuLP.
Orange « Modèle IA · démo » : Random Forest entraîné sur trop peu de pannes pour être fiable.
Gris « Règle » : calcul simple (moyenne, seuils, tri glouton), pas un modèle d'IA.
"""
from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from infrastructure.services.artifacts import is_ml_version

register = template.Library()


def _is_demo(version):
    if not version.startswith("random-forest"):
        return False
    from infrastructure.services.risk import load_model

    artifact = load_model()
    return bool(artifact and artifact.get("version") == version and artifact.get("metrics", {}).get("demo"))


@register.simple_tag
def ml_badge(version):
    if not version:
        # mark_safe, not format_html: without arguments format_html is deprecated (an error in Django 6).
        return mark_safe('<span class="badge text-bg-light border" title="Not calculated yet">not calculated</span>')
    if is_ml_version(version):
        if _is_demo(version):
            return format_html(
                '<span class="badge text-bg-warning" title="Model trained on too few recorded breakdowns: '
                'it demonstrates the method, the prediction is not reliable. ({})">AI model · demo</span>', version)
        return format_html('<span class="badge text-bg-success" title="Result of a trained AI model or of a solver ({})">'
                           'AI model</span>', version)
    return format_html('<span class="badge text-bg-secondary" title="Simple rule, not an AI model ({})">Rule</span>', version)
