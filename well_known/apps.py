from django.apps import AppConfig


class WellKnownConfig(AppConfig):
    name = "well_known"
    default_auto_field = "django.db.models.BigAutoField"

    def ready(self):
        from . import signals  # noqa: F401
