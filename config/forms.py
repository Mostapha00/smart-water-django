"""
Checks shared by the forms of the four modules.

A date typed with a wrong year (0026 instead of 2026, 20226...) used to be saved as it was. At the two ends
of the calendar (year 1, year 9999) the conversion to UTC overflows: the form, and then every page that
reads the record, answered with a server error. Dates are therefore limited to MIN_YEAR–MAX_YEAR.
"""
from django import forms
from django.core.exceptions import ValidationError

MIN_YEAR, MAX_YEAR = 1800, 2100


def validate_plausible_year(value):
    """For a date or a date-time: its year must be between MIN_YEAR and MAX_YEAR."""
    if value is not None and not MIN_YEAR <= value.year <= MAX_YEAR:
        raise ValidationError(f"Enter a date between {MIN_YEAR} and {MAX_YEAR}.", code="implausible_date")


class PlausibleDatesMixin:
    """Adds validate_plausible_year to every date and date-time field of the form."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field in self.fields.values():
            if isinstance(field, (forms.DateField, forms.DateTimeField)):
                field.validators.append(validate_plausible_year)
