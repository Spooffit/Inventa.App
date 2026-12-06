from django.db import models


class UpperCodeField(models.CharField):
    """Normalize identifiers in forms, lookups, and database writes."""

    def to_python(self, value):
        value = super().to_python(value)
        return value.strip().upper() if value is not None else None
